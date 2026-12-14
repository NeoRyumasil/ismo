"""
SPARQL Tools & Groq Tool Schema untuk Ontologi ISMO (ismo_inferred.ttl).
Seluruh fungsi menjalankan query read-only terhadap objek rdflib.Graph di memori.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional

from rdflib import Graph, Literal, URIRef

# ==============================================================================
# KONSTANTA PREFIX & NAMESPACE
# ==============================================================================

ISMO_URI = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"

SPARQL_PREFIXES = f"""PREFIX ismo: <{ISMO_URI}>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""

MAX_CUSTOM_SPARQL_ROWS = 100
MAX_LIMIT_PARAM = 200

# Kata kunci yang dilarang pada custom SPARQL (hanya izinkan SELECT read-only)
FORBIDDEN_SPARQL_KEYWORDS = re.compile(
    r"\b(INSERT|DELETE|DROP|CLEAR|LOAD|CREATE|COPY|MOVE|ADD|WITH|CONSTRUCT|DESCRIBE|ASK)\b",
    flags=re.IGNORECASE,
)


# ==============================================================================
# HELPER FORMATTING & SANITASI
# ==============================================================================

def _local_name(node: Any) -> Optional[str]:
    """Mengekstrak local name dari URIRef atau nilai Python primitif dari Literal."""
    if node is None:
        return None
    if isinstance(node, URIRef):
        s = str(node)
        if "#" in s:
            return s.rsplit("#", 1)[-1]
        return s.rstrip("/").rsplit("/", 1)[-1]
    if isinstance(node, Literal):
        return str(node)
    return str(node)


def _to_number_or_str(node: Any) -> Any:
    """Mengonversi Literal numerik ke float/int Python yang rapi untuk JSON."""
    if node is None:
        return None
    if isinstance(node, Literal):
        val = node.toPython()
        # Konversi Decimal ke float/int agar serializable oleh json.dumps
        if hasattr(val, "__float__") and not isinstance(val, (int, float, bool)):
            fval = float(val)
            return int(fval) if fval.is_integer() else fval
        if hasattr(val, "isoformat"):
            return val.isoformat()
        return val
    return _local_name(node)


def _format_date(node: Any) -> Optional[str]:
    """Mengambil tanggal YYYY-MM-DD yang bersih dari xsd:dateTime / Literal."""
    if node is None:
        return None
    text = str(node)
    if "T" in text:
        return text.split("T", 1)[0]
    return text


def _sanitize_sparql_string(value: str) -> str:
    """Membersihkan input string sebelum dimasukkan ke literal SPARQL."""
    return value.strip().replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


def _clamp_limit(limit: Any, default: int = 50) -> int:
    """Memastikan parameter limit adalah integer positif yang aman."""
    try:
        parsed = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(parsed, MAX_LIMIT_PARAM))


# ==============================================================================
# 7 FUNGSI TOOL SPARQL
# ==============================================================================

def get_stock_detail(graph: Graph, ticker: str) -> Dict[str, Any]:
    """
    1. Mengambil profil lengkap saham berdasarkan ismo:tickerSymbol (case-insensitive).
    Mencakup displayCode, listedOnBoard, tradedWithMechanism, status syariah,
    referencePrice, minPriceIDR, araPercentage, arbPercentage, dan daftar notasi khusus.
    """
    clean_ticker = _sanitize_sparql_string(ticker).upper()
    if not clean_ticker:
        return {"found": False, "ticker": ticker, "message": "Ticker tidak boleh kosong."}

    # Query profil utama saham
    profile_query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT
        ?share ?ticker ?displayCode ?board ?mechanism
        ?refPrice ?minPrice ?ara ?arb ?listingDate
        ?issuerName ?sectorLabel
    WHERE {{
        ?share rdf:type ismo:IDXListedShare ;
               ismo:tickerSymbol ?ticker .
        FILTER(UCASE(STR(?ticker)) = "{clean_ticker}")

        OPTIONAL {{ ?share ismo:displayCode ?displayCode . }}
        OPTIONAL {{ ?share ismo:listedOnBoard ?board . }}
        OPTIONAL {{ ?share ismo:tradedWithMechanism ?mechanism . }}
        OPTIONAL {{ ?share ismo:referencePrice ?refPrice . }}
        OPTIONAL {{ ?share ismo:minPriceIDR ?minPrice . }}
        OPTIONAL {{ ?share ismo:araPercentage ?ara . }}
        OPTIONAL {{ ?share ismo:arbPercentage ?arb . }}
        OPTIONAL {{ ?share ismo:listingDate ?listingDate . }}
        OPTIONAL {{
            ?share ismo:issuedBy ?issuer .
            OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
            OPTIONAL {{
                ?issuer ismo:belongsToSector ?sector .
                OPTIONAL {{ ?sector rdfs:label ?sectorLabel . }}
            }}
        }}
    }}
    LIMIT 1
    """

    rows = list(graph.query(profile_query))
    if not rows:
        return {
            "found": False,
            "ticker": clean_ticker,
            "message": f"Saham dengan ticker '{clean_ticker}' tidak ditemukan di ontologi ISMO.",
        }

    row = rows[0]

    # Ambil seluruh tipe kelas (termasuk hasil reasoning) milik saham
    types_query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?cls
    WHERE {{
        ?share rdf:type ismo:IDXListedShare ;
               ismo:tickerSymbol ?ticker ;
               rdf:type ?cls .
        FILTER(UCASE(STR(?ticker)) = "{clean_ticker}")
    }}
    """
    share_types = {_local_name(t.cls) for t in graph.query(types_query)}

    # Tentukan status syariah secara jelas dari kelas inferred
    is_sharia = "ShariaCompliantShare" in share_types
    is_non_sharia = "NonShariaShare" in share_types
    is_sharia_issuer = "ShariaIssuerShare" in share_types
    is_screened_sharia = "ScreenedShariaShare" in share_types

    if is_sharia:
        if is_sharia_issuer:
            sharia_status = "ShariaCompliantShare (Kategori I - Emiten Syariah)"
        elif is_screened_sharia:
            sharia_status = "ShariaCompliantShare (Kategori II - Lolos Screening DES)"
        else:
            sharia_status = "ShariaCompliantShare (Masuk DES OJK)"
    elif is_non_sharia:
        sharia_status = "NonShariaShare (Non-Syariah)"
    else:
        sharia_status = "Tidak terklasifikasi di DES OJK"

    # Query daftar notasi khusus milik saham
    notations_query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?code ?meaning
    WHERE {{
        ?share rdf:type ismo:IDXListedShare ;
               ismo:tickerSymbol ?ticker ;
               ismo:hasSpecialNotation ?notation .
        FILTER(UCASE(STR(?ticker)) = "{clean_ticker}")
        OPTIONAL {{ ?notation ismo:notationCode ?code . }}
        OPTIONAL {{ ?notation ismo:notationMeaning ?meaning . }}
    }}
    ORDER BY ?code
    """
    notations: List[Dict[str, Optional[str]]] = [
        {
            "notationCode": _local_name(n.code),
            "notationMeaning": _local_name(n.meaning),
        }
        for n in graph.query(notations_query)
    ]

    # Query indeks saham (jika ada)
    indices_query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?indexLabel ?index
    WHERE {{
        ?share rdf:type ismo:IDXListedShare ;
               ismo:tickerSymbol ?ticker ;
               ismo:includedInIndex ?index .
        FILTER(UCASE(STR(?ticker)) = "{clean_ticker}")
        OPTIONAL {{ ?index rdfs:label ?indexLabel . }}
    }}
    ORDER BY ?indexLabel
    """
    indices = [
        _local_name(idx.indexLabel) or _local_name(idx.index)
        for idx in graph.query(indices_query)
    ]

    return {
        "found": True,
        "tickerSymbol": _local_name(row.ticker),
        "displayCode": _local_name(row.displayCode),
        "issuerName": _local_name(row.issuerName),
        "sector": _local_name(row.sectorLabel),
        "listedOnBoard": _local_name(row.board),
        "tradedWithMechanism": _local_name(row.mechanism),
        "listingDate": _format_date(row.listingDate),
        "shariaStatus": sharia_status,
        "referencePrice": _to_number_or_str(row.refPrice),
        "minPriceIDR": _to_number_or_str(row.minPrice),
        "araPercentage": _to_number_or_str(row.ara),
        "arbPercentage": _to_number_or_str(row.arb),
        "hasSpecialNotation": notations,
        "includedInIndex": indices,
        "isFlaggedSharia": "FlaggedShariaShare" in share_types,
        "isWatchlist": "WatchlistListedShare" in share_types,
        "isHighRiskWatchlist": "HighRiskWatchlistShare" in share_types,
        "isPreOpeningEligible": "PreOpeningEligibleShare" in share_types,
    }


def get_flagged_sharia_shares(graph: Graph, limit: int = 50) -> List[Dict[str, Any]]:
    """
    2. Mengambil daftar saham bertipe ismo:FlaggedShariaShare beserta
    tickerSymbol, displayCode, issuerName, listedOnBoard, dan notationCode.
    """
    safe_limit = _clamp_limit(limit, default=50)
    query = SPARQL_PREFIXES + f"""
    SELECT ?ticker ?displayCode ?issuerName ?board
           (GROUP_CONCAT(DISTINCT STR(?code); separator=", ") AS ?notations)
    WHERE {{
        ?share rdf:type ismo:FlaggedShariaShare ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL {{ ?share ismo:displayCode ?displayCode . }}
        OPTIONAL {{ ?share ismo:listedOnBoard ?board . }}
        OPTIONAL {{
            ?share ismo:issuedBy ?issuer .
            OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
        }}
        OPTIONAL {{
            ?share ismo:hasSpecialNotation ?notation .
            ?notation ismo:notationCode ?code .
        }}
    }}
    GROUP BY ?ticker ?displayCode ?issuerName ?board
    ORDER BY ?ticker
    LIMIT {safe_limit}
    """

    results: List[Dict[str, Any]] = []
    for row in graph.query(query):
        results.append(
            {
                "tickerSymbol": _local_name(row.ticker),
                "displayCode": _local_name(row.displayCode),
                "issuerName": _local_name(row.issuerName),
                "listedOnBoard": _local_name(row.board),
                "notationCode": _local_name(row.notations) or None,
            }
        )
    return results


def get_watchlist_shares(
    graph: Graph,
    high_risk_only: bool = False,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """
    3. Mengambil saham bertipe ismo:WatchlistListedShare (atau
    ismo:HighRiskWatchlistShare jika high_risk_only=True) beserta
    tickerSymbol, displayCode, referencePrice, dan notasinya.
    """
    safe_limit = _clamp_limit(limit, default=50)
    target_class = "ismo:HighRiskWatchlistShare" if high_risk_only else "ismo:WatchlistListedShare"

    query = SPARQL_PREFIXES + f"""
    SELECT ?ticker ?displayCode ?issuerName ?refPrice ?board
           (GROUP_CONCAT(DISTINCT STR(?code); separator=", ") AS ?notations)
    WHERE {{
        ?share rdf:type {target_class} ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL {{ ?share ismo:displayCode ?displayCode . }}
        OPTIONAL {{ ?share ismo:referencePrice ?refPrice . }}
        OPTIONAL {{ ?share ismo:listedOnBoard ?board . }}
        OPTIONAL {{
            ?share ismo:issuedBy ?issuer .
            OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
        }}
        OPTIONAL {{
            ?share ismo:hasSpecialNotation ?notation .
            ?notation ismo:notationCode ?code .
        }}
    }}
    GROUP BY ?ticker ?displayCode ?issuerName ?refPrice ?board
    ORDER BY ?ticker
    LIMIT {safe_limit}
    """

    results: List[Dict[str, Any]] = []
    for row in graph.query(query):
        results.append(
            {
                "tickerSymbol": _local_name(row.ticker),
                "displayCode": _local_name(row.displayCode),
                "issuerName": _local_name(row.issuerName),
                "listedOnBoard": _local_name(row.board),
                "referencePrice": _to_number_or_str(row.refPrice),
                "notations": _local_name(row.notations) or None,
            }
        )
    return results


def get_dividend_schedule(graph: Graph, ticker: str) -> List[Dict[str, Any]]:
    """
    4. Mengambil data aksi korporasi dividen (ismo:hasCorporateAction bertipe
    ismo:DividendAction) untuk ticker tertentu.
    """
    clean_ticker = _sanitize_sparql_string(ticker).upper()
    if not clean_ticker:
        return []

    query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT
        ?ticker ?action ?cumDate ?exDate ?recordingDate ?paymentDate
        ?dividendPerShareIDR ?totalCashDividendIDR ?specificType
    WHERE {{
        ?share rdf:type ismo:IDXListedShare ;
               ismo:tickerSymbol ?ticker ;
               ismo:hasCorporateAction ?action .
        ?action rdf:type ismo:DividendAction .
        FILTER(UCASE(STR(?ticker)) = "{clean_ticker}")

        OPTIONAL {{ ?action ismo:cumDate ?cumDate . }}
        OPTIONAL {{ ?action ismo:exDate ?exDate . }}
        OPTIONAL {{ ?action ismo:recordingDate ?recordingDate . }}
        OPTIONAL {{ ?action ismo:paymentDate ?paymentDate . }}
        OPTIONAL {{ ?action ismo:dividendPerShareIDR ?dividendPerShareIDR . }}
        OPTIONAL {{ ?action ismo:totalCashDividendIDR ?totalCashDividendIDR . }}
        OPTIONAL {{
            ?action rdf:type ?specificType .
            FILTER(?specificType IN (ismo:InterimCashDividend, ismo:CashDividend))
        }}
    }}
    ORDER BY ?cumDate
    """

    results: List[Dict[str, Any]] = []
    seen_actions: Dict[str, Dict[str, Any]] = {}
    for row in graph.query(query):
        action_name = _local_name(row.action) or ""
        div_type = _local_name(row.specificType) or "DividendAction"
        if action_name in seen_actions:
            # Prioritaskan InterimCashDividend jika muncul lebih spesifik
            if div_type == "InterimCashDividend":
                seen_actions[action_name]["dividendType"] = div_type
            continue
        record = {
            "tickerSymbol": _local_name(row.ticker),
            "dividendAction": action_name,
            "dividendType": div_type,
            "cumDate": _format_date(row.cumDate),
            "exDate": _format_date(row.exDate),
            "recordingDate": _format_date(row.recordingDate),
            "paymentDate": _format_date(row.paymentDate),
            "dividendPerShareIDR": _to_number_or_str(row.dividendPerShareIDR),
            "totalCashDividendIDR": _to_number_or_str(row.totalCashDividendIDR),
        }
        seen_actions[action_name] = record
        results.append(record)
    return results


def get_notation_meaning(graph: Graph, notation_code: str) -> Dict[str, Any]:
    """
    5. Mengambil arti notasi khusus BEI (ismo:SpecialNotation) berdasarkan
    ismo:notationCode (mis. X, E, L, Y, M, F).
    """
    clean_code = _sanitize_sparql_string(notation_code).upper()
    if not clean_code:
        return {"found": False, "notationCode": notation_code, "message": "Kode notasi tidak boleh kosong."}

    query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?notation ?code ?meaning ?category
    WHERE {{
        ?notation rdf:type ismo:SpecialNotation ;
                  ismo:notationCode ?code ;
                  ismo:notationMeaning ?meaning .
        FILTER(UCASE(STR(?code)) = "{clean_code}")
        OPTIONAL {{
            ?notation rdf:type ?category .
            ?category rdfs:subClassOf ismo:SpecialNotation .
            FILTER(?category != ismo:SpecialNotation)
        }}
    }}
    LIMIT 1
    """

    rows = list(graph.query(query))
    if not rows:
        return {
            "found": False,
            "notationCode": clean_code,
            "message": f"Notasi khusus dengan kode '{clean_code}' tidak ditemukan di ontologi ISMO.",
        }

    row = rows[0]
    return {
        "found": True,
        "notationURI": _local_name(row.notation),
        "notationCode": _local_name(row.code),
        "categoryClass": _local_name(row.category),
        "notationMeaning": _local_name(row.meaning),
    }


def get_preopening_eligible_shares(graph: Graph, limit: int = 50) -> List[Dict[str, Any]]:
    """
    6. Mengambil daftar saham bertipe ismo:PreOpeningEligibleShare.
    """
    safe_limit = _clamp_limit(limit, default=50)
    query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?ticker ?displayCode ?issuerName ?board ?mechanism
    WHERE {{
        ?share rdf:type ismo:PreOpeningEligibleShare ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL {{ ?share ismo:displayCode ?displayCode . }}
        OPTIONAL {{ ?share ismo:listedOnBoard ?board . }}
        OPTIONAL {{ ?share ismo:tradedWithMechanism ?mechanism . }}
        OPTIONAL {{
            ?share ismo:issuedBy ?issuer .
            OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
        }}
    }}
    ORDER BY ?ticker
    LIMIT {safe_limit}
    """

    results: List[Dict[str, Any]] = []
    for row in graph.query(query):
        results.append(
            {
                "tickerSymbol": _local_name(row.ticker),
                "displayCode": _local_name(row.displayCode),
                "issuerName": _local_name(row.issuerName),
                "listedOnBoard": _local_name(row.board),
                "tradedWithMechanism": _local_name(row.mechanism),
            }
        )
    return results


def _strip_sparql_comments_and_strings(query: str) -> str:
    """Menghapus komentar (# ...) dan literal string untuk validasi keamanan SELECT."""
    # Hapus komentar baris (#...) di luar URI <...>
    no_comments_lines = []
    for line in query.splitlines():
        cleaned = re.sub(r"#(?![^<]*>).*$", "", line)
        no_comments_lines.append(cleaned)
    text = "\n".join(no_comments_lines)
    # Ganti isi string literal dengan string kosong agar keyword di dalam literal tidak memicu false positive
    text = re.sub(r'"""[\s\S]*?"""', '""', text)
    text = re.sub(r"'''[\s\S]*?'''", "''", text)
    text = re.sub(r'"(?:\\.|[^"\\])*"', '""', text)
    text = re.sub(r"'(?:\\.|[^'\\])*'", "''", text)
    return text


def run_custom_sparql(graph: Graph, sparql_query: str) -> List[Dict[str, Any]]:
    """
    7. Fallback untuk pertanyaan data spesifik di luar 6 tool utama.
    Hanya mengizinkan query SELECT (menolak INSERT, DELETE, DROP, dll.).
    """
    raw_query = (sparql_query or "").strip()
    if not raw_query:
        raise ValueError("Parameter sparql_query tidak boleh kosong.")

    sanitized_for_check = _strip_sparql_comments_and_strings(raw_query)

    # Tolak kata kunci modifikasi / non-SELECT
    forbidden = FORBIDDEN_SPARQL_KEYWORDS.search(sanitized_for_check)
    if forbidden:
        raise ValueError(
            f"Query SPARQL ditolak: perintah '{forbidden.group(1).upper()}' tidak diizinkan. "
            "Hanya query SELECT read-only yang diperbolehkan."
        )

    # Pastikan query benar-benar merupakan SELECT setelah deklarasi PREFIX/BASE opsional
    without_prolog = re.sub(
        r"^\s*((?:PREFIX\s+[A-Za-z0-9_-]*:\s*<[^>]+>|BASE\s+<[^>]+>)\s*)*",
        "",
        sanitized_for_check,
        flags=re.IGNORECASE,
    )
    if not re.match(r"^SELECT\b", without_prolog, flags=re.IGNORECASE):
        raise ValueError("Query SPARQL ditolak: hanya query SELECT yang diperbolehkan.")

    # Tambahkan prefix ismo standar otomatis jika belum dideklarasikan di query
    full_query = raw_query
    if not re.search(r"PREFIX\s+ismo\s*:", raw_query, flags=re.IGNORECASE):
        full_query = SPARQL_PREFIXES + "\n" + raw_query

    qres = graph.query(full_query)
    var_names = [str(v) for v in (qres.vars or [])]

    rows_out: List[Dict[str, Any]] = []
    for idx, row in enumerate(qres):
        if idx >= MAX_CUSTOM_SPARQL_ROWS:
            break
        record: Dict[str, Any] = {}
        for col_idx, var_name in enumerate(var_names):
            record[var_name] = _to_number_or_str(row[col_idx])
        rows_out.append(record)

    return rows_out


# ==============================================================================
# REGISTRY TOOL & JSON SCHEMA UNTUK GROQ FUNCTION CALLING
# ==============================================================================

TOOL_DISPATCHER: Dict[str, Callable[..., Any]] = {
    "get_stock_detail": get_stock_detail,
    "get_flagged_sharia_shares": get_flagged_sharia_shares,
    "get_watchlist_shares": get_watchlist_shares,
    "get_dividend_schedule": get_dividend_schedule,
    "get_notation_meaning": get_notation_meaning,
    "get_preopening_eligible_shares": get_preopening_eligible_shares,
    "run_custom_sparql": run_custom_sparql,
}


def execute_tool(graph: Graph, tool_name: str, tool_args: Dict[str, Any]) -> Any:
    """Mengeksekusi tool SPARQL berdasarkan nama dan argumennya."""
    func = TOOL_DISPATCHER.get(tool_name)
    if func is None:
        raise ValueError(f"Tool '{tool_name}' tidak dikenal.")
    return func(graph, **tool_args)


TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_stock_detail",
            "description": (
                "Mengambil profil lengkap sebuah saham di BEI berdasarkan kode ticker "
                "(misal BBCA, BBRI, BRIS, TLKM, SMGR, LAPD): kode tampil, nama emiten, "
                "sektor IDX-IC, papan pencatatan, mekanisme perdagangan (Continuous/Full Call Auction), "
                "status syariah DES OJK (ShariaCompliantShare/NonShariaShare), harga referensi, "
                "harga minimum, batas ARA/ARB, serta daftar notasi khusus."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "Kode ticker saham 4 huruf di BEI (contoh: 'BBCA', 'BRIS', 'SMGR').",
                    }
                },
                "required": ["ticker"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_flagged_sharia_shares",
            "description": (
                "Mengambil daftar saham syariah (DES OJK) yang memiliki notasi khusus BEI "
                "(kelas ismo:FlaggedShariaShare), lengkap dengan ticker, displayCode, dan kode notasinya."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Jumlah maksimum saham yang dikembalikan (default 50).",
                        "default": 50,
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_watchlist_shares",
            "description": (
                "Mengambil daftar saham yang masuk Papan Pemantauan Khusus / Watchlist (FCA) "
                "(kelas ismo:WatchlistListedShare), atau khusus yang berisiko tinggi "
                "(ismo:HighRiskWatchlistShare) jika high_risk_only=true."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "high_risk_only": {
                        "type": "boolean",
                        "description": (
                            "Set true untuk hanya mengambil saham watchlist berisiko tinggi "
                            "(HighRiskWatchlistShare); false untuk semua WatchlistListedShare."
                        ),
                        "default": False,
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Jumlah maksimum saham yang dikembalikan (default 50).",
                        "default": 50,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_dividend_schedule",
            "description": (
                "Mengambil jadwal dan nominal aksi korporasi dividen tunai "
                "(cumDate, exDate, recordingDate, paymentDate, dividendPerShareIDR, "
                "totalCashDividendIDR) untuk kode ticker saham tertentu."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "Kode ticker saham BEI (contoh: 'BBCA', 'BBRI', 'BMRI', 'BRIS', 'TLKM').",
                    }
                },
                "required": ["ticker"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_notation_meaning",
            "description": (
                "Mengambil arti resmi dan kategori dari kode Notasi Khusus BEI "
                "(misal 'X', 'E', 'L', 'Y', 'M', 'F', 'B', 'D', 'A', 'S', 'C', 'Q', 'G', 'V', 'N', 'K', 'I', 'P')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "notation_code": {
                        "type": "string",
                        "description": "Satu huruf kode notasi khusus BEI (contoh: 'X', 'E', 'F', 'L').",
                    }
                },
                "required": ["notation_code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_preopening_eligible_shares",
            "description": (
                "Mengambil daftar saham yang berhak mengikuti sesi Pre-Opening BEI "
                "(kelas ismo:PreOpeningEligibleShare)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Jumlah maksimum saham yang dikembalikan (default 50).",
                        "default": 50,
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_custom_sparql",
            "description": (
                "Menjalankan query SPARQL SELECT read-only kustom terhadap ontologi ISMO "
                "sebagai fallback untuk pertanyaan data spesifik yang tidak tercakup oleh 6 tool lainnya "
                "(misal menghitung total saham syariah, mencari saham per sektor/indeks/papan tertentu, "
                "atau daftar semua emiten syariah Kategori I). "
                "Gunakan prefix ismo: <http://www.semanticweb.org/ismo/ontologies/2026/ismo#>."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sparql_query": {
                        "type": "string",
                        "description": (
                            "Query SPARQL SELECT yang valid (hanya SELECT, dilarang INSERT/DELETE/DROP). "
                            "Kelas utama: IDXListedShare, ShariaCompliantShare, NonShariaShare, "
                            "ShariaIssuerShare, ScreenedShariaShare, FlaggedShariaShare, "
                            "WatchlistListedShare, HighRiskWatchlistShare, PreOpeningEligibleShare, "
                            "DividendAction, SpecialNotation, ListedIssuer, IDXICSector, ListingBoard, EquityIndex."
                        ),
                    }
                },
                "required": ["sparql_query"],
            },
        },
    },
]
