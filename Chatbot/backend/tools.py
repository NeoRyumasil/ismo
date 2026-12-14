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

DEFAULT_LIST_LIMIT = 15
MAX_LIST_LIMIT = 20
MAX_CUSTOM_SPARQL_ROWS = 15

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


def _clean_optional_str(value: Any) -> Optional[str]:
    """Menormalisasi parameter string opsional; None, '', 'null', atau 'none' dianggap None."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none"}:
        return None
    return text


def _clean_optional_bool(value: Any, default: bool = False) -> bool:
    """Menormalisasi parameter boolean opsional secara aman."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "ya"}:
        return True
    if text in {"false", "0", "no", "tidak", "", "null", "none"}:
        return False
    return default


def _clamp_limit(
    limit: Any,
    default: int = DEFAULT_LIST_LIMIT,
    max_val: int = MAX_LIST_LIMIT,
) -> int:
    """Memastikan parameter limit adalah integer positif dalam batas hemat token."""
    if limit is None or isinstance(limit, bool):
        return default
    if isinstance(limit, str) and limit.strip().lower() in {"", "null", "none"}:
        return default
    try:
        parsed = int(limit)
    except (TypeError, ValueError):
        return default
    return max(1, min(parsed, max_val))


def _compact_dict(record: Dict[str, Any]) -> Dict[str, Any]:
    """Menghapus key bernilai None atau string kosong agar payload JSON hemat token."""
    compacted: Dict[str, Any] = {}
    for key, val in record.items():
        if val is None:
            continue
        if isinstance(val, str) and not val.strip():
            continue
        compacted[key] = val
    return compacted


def _pack_list_result(items: List[Dict[str, Any]], limit: int) -> Dict[str, Any]:
    """Membungkus hasil daftar menjadi struktur ringkas {total_found, showing, data}."""
    total_found = len(items)
    shown = [_compact_dict(item) for item in items[:limit]]
    return {
        "total_found": total_found,
        "showing": len(shown),
        "data": shown,
    }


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
            sharia_status = "Saham Syariah — Kategori I (Emiten Syariah DES OJK)"
        elif is_screened_sharia:
            sharia_status = "Saham Syariah — Kategori II (Lolos Screening DES OJK)"
        else:
            sharia_status = "Saham Syariah (Terdaftar DES OJK)"
    elif is_non_sharia:
        sharia_status = "Saham Non-Syariah"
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
    notations: List[Dict[str, Any]] = [
        _compact_dict(
            {
                "notationCode": _local_name(n.code),
                "notationMeaning": _local_name(n.meaning),
            }
        )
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

    return _compact_dict(
        {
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
    )


def get_flagged_sharia_shares(
    graph: Graph,
    limit: Optional[int] = DEFAULT_LIST_LIMIT,
) -> Dict[str, Any]:
    """
    2. Mengambil daftar saham bertipe ismo:FlaggedShariaShare secara ringkas
    dalam format {total_found, showing, data}.
    """
    safe_limit = _clamp_limit(limit, default=DEFAULT_LIST_LIMIT)
    query = SPARQL_PREFIXES + """
    SELECT ?ticker ?displayCode ?issuerName ?board
           (GROUP_CONCAT(DISTINCT STR(?code); separator=", ") AS ?notations)
    WHERE {
        ?share rdf:type ismo:FlaggedShariaShare ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL { ?share ismo:displayCode ?displayCode . }
        OPTIONAL { ?share ismo:listedOnBoard ?board . }
        OPTIONAL {
            ?share ismo:issuedBy ?issuer .
            OPTIONAL { ?issuer ismo:issuerName ?issuerName . }
        }
        OPTIONAL {
            ?share ismo:hasSpecialNotation ?notation .
            ?notation ismo:notationCode ?code .
        }
    }
    GROUP BY ?ticker ?displayCode ?issuerName ?board
    ORDER BY ?ticker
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
    return _pack_list_result(results, safe_limit)


def get_watchlist_shares(
    graph: Graph,
    high_risk_only: Optional[bool] = False,
    limit: Optional[int] = DEFAULT_LIST_LIMIT,
) -> Dict[str, Any]:
    """
    3. Mengambil saham bertipe ismo:WatchlistListedShare (atau
    ismo:HighRiskWatchlistShare jika high_risk_only=True) dalam format
    ringkas {total_found, showing, data}.
    """
    safe_limit = _clamp_limit(limit, default=DEFAULT_LIST_LIMIT)
    is_high_risk = _clean_optional_bool(high_risk_only, default=False)
    target_class = "ismo:HighRiskWatchlistShare" if is_high_risk else "ismo:WatchlistListedShare"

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
    return _pack_list_result(results, safe_limit)


def get_dividend_schedule(graph: Graph, ticker: str) -> Dict[str, Any]:
    """
    4. Mengambil data aksi korporasi dividen (ismo:hasCorporateAction bertipe
    ismo:DividendAction) untuk ticker tertentu dalam format {total_found, showing, data}.
    """
    clean_ticker = _sanitize_sparql_string(ticker).upper()
    if not clean_ticker:
        return {"total_found": 0, "showing": 0, "data": []}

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
    return _pack_list_result(results, MAX_LIST_LIMIT)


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
    return _compact_dict(
        {
            "found": True,
            "notationURI": _local_name(row.notation),
            "notationCode": _local_name(row.code),
            "categoryClass": _local_name(row.category),
            "notationMeaning": _local_name(row.meaning),
        }
    )


def get_preopening_eligible_shares(
    graph: Graph,
    limit: Optional[int] = DEFAULT_LIST_LIMIT,
) -> Dict[str, Any]:
    """
    6. Mengambil daftar saham bertipe ismo:PreOpeningEligibleShare dalam format
    ringkas {total_found, showing, data}.
    """
    safe_limit = _clamp_limit(limit, default=DEFAULT_LIST_LIMIT)
    query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?ticker ?displayCode ?issuerName ?board ?mechanism
    WHERE {
        ?share rdf:type ismo:PreOpeningEligibleShare ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL { ?share ismo:displayCode ?displayCode . }
        OPTIONAL { ?share ismo:listedOnBoard ?board . }
        OPTIONAL { ?share ismo:tradedWithMechanism ?mechanism . }
        OPTIONAL {
            ?share ismo:issuedBy ?issuer .
            OPTIONAL { ?issuer ismo:issuerName ?issuerName . }
        }
    }
    ORDER BY ?ticker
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
    return _pack_list_result(results, safe_limit)


def _map_trading_mechanism(mechanism: Optional[str]) -> Optional[str]:
    """Memetakan input nama mekanisme perdagangan ke URI lokal ismo:*."""
    if not mechanism or not mechanism.strip():
        return None
    norm = re.sub(r"[\s_-]+", " ", mechanism.strip().lower())
    if "fca" in norm or "full call" in norm or "call auction" in norm:
        return "ismo:Mekanisme_Full_Call_Auction"
    if "continuous" in norm or "reguler" in norm or "regular" in norm:
        return "ismo:Mekanisme_Continuous_Auction"
    return None


def get_shares_by_notation_and_mechanism(
    graph: Graph,
    notation_codes: Optional[List[str]] = None,
    mechanism: Optional[str] = None,
    limit: Optional[int] = DEFAULT_LIST_LIMIT,
) -> Dict[str, Any]:
    """
    7. Mengambil daftar saham berdasarkan kombinasi notasi khusus (logika OR)
    dan/atau mekanisme perdagangan (Full Call Auction / Continuous Auction)
    dalam format ringkas {total_found, showing, data}.
    """
    safe_limit = _clamp_limit(limit, default=DEFAULT_LIST_LIMIT)

    # Normalisasi notation_codes (mendukung list[str], None, "", "null", atau string dipisah koma)
    cleaned_codes: List[str] = []
    if notation_codes is not None:
        if isinstance(notation_codes, str):
            norm_str = _clean_optional_str(notation_codes)
            raw_items = [c for c in norm_str.split(",")] if norm_str else []
        else:
            raw_items = list(notation_codes)
        for code in raw_items:
            cleaned = _clean_optional_str(code)
            if not cleaned:
                continue
            c = _sanitize_sparql_string(cleaned).upper()
            if c and c not in cleaned_codes:
                cleaned_codes.append(c)

    # Pemetaan mekanisme perdagangan (abaikan None / "" / "null")
    clean_mechanism = _clean_optional_str(mechanism)
    mech_uri: Optional[str] = None
    if clean_mechanism:
        mech_uri = _map_trading_mechanism(clean_mechanism)
        if mech_uri is None:
            return {
                "total_found": 0,
                "showing": 0,
                "data": [],
                "message": (
                    f"Mekanisme perdagangan '{clean_mechanism}' tidak dikenali. "
                    "Gunakan 'Full Call Auction' (FCA) atau 'Continuous Auction'."
                ),
            }

    # Susun klausa WHERE secara dinamis
    where_clauses: List[str] = [
        "?share rdf:type ismo:IDXListedShare ;",
        "       ismo:tickerSymbol ?ticker .",
    ]

    if mech_uri:
        where_clauses.append(f"?share ismo:tradedWithMechanism {mech_uri} .")
        where_clauses.append(f"BIND({mech_uri} AS ?mech)")
    else:
        where_clauses.append("OPTIONAL { ?share ismo:tradedWithMechanism ?mech . }")

    if cleaned_codes:
        in_list = ", ".join(f'"{c}"' for c in cleaned_codes)
        where_clauses.append(
            "?share ismo:hasSpecialNotation ?matchNotation .\n"
            "        ?matchNotation ismo:notationCode ?matchCode .\n"
            f"        FILTER(UCASE(STR(?matchCode)) IN ({in_list}))"
        )

    where_clauses.extend(
        [
            "OPTIONAL { ?share ismo:displayCode ?displayCode . }",
            "OPTIONAL { ?share ismo:issuedBy ?issuer . OPTIONAL { ?issuer ismo:issuerName ?issuerName . } }",
            "OPTIONAL { ?share ismo:hasSpecialNotation ?allNotation . ?allNotation ismo:notationCode ?allCode . }",
        ]
    )

    where_block = "\n        ".join(where_clauses)
    query = SPARQL_PREFIXES + f"""
    SELECT ?ticker ?displayCode ?issuerName ?mech
           (GROUP_CONCAT(DISTINCT STR(?allCode); separator=", ") AS ?notations)
    WHERE {{
        {where_block}
    }}
    GROUP BY ?ticker ?displayCode ?issuerName ?mech
    ORDER BY ?ticker
    """

    results: List[Dict[str, Any]] = []
    for row in graph.query(query):
        raw_notations = _local_name(row.notations) or ""
        sorted_notations = ", ".join(
            sorted({c.strip() for c in raw_notations.split(",") if c.strip()})
        )
        results.append(
            {
                "ticker": _local_name(row.ticker),
                "displayCode": _local_name(row.displayCode),
                "issuerName": _local_name(row.issuerName),
                "notations": sorted_notations or None,
                "mechanism": _local_name(row.mech),
            }
        )
    return _pack_list_result(results, safe_limit)


def _map_listing_board(board_name: Optional[str]) -> Optional[str]:
    """Memetakan nama papan pencatatan ke URI lokal ismo:Papan_*."""
    if not board_name or not board_name.strip():
        return None
    norm = re.sub(r"[\s_-]+", " ", board_name.strip().lower())
    if "utama" in norm or "main" in norm:
        return "ismo:Papan_Utama"
    if "pengembangan" in norm or "development" in norm:
        return "ismo:Papan_Pengembangan"
    if "akselerasi" in norm or "acceleration" in norm:
        return "ismo:Papan_Akselerasi"
    if "ekonomi baru" in norm or "new economy" in norm:
        return "ismo:Papan_Ekonomi_Baru"
    if "pemantauan khusus" in norm or "watchlist" in norm or "fca" in norm:
        return "ismo:Papan_Pemantauan_Khusus"
    return None


def get_listing_boards_summary(
    graph: Graph,
    board_name: Optional[str] = None,
    sample_limit: Optional[int] = 8,
) -> Dict[str, Any]:
    """
    8. Mengambil ringkasan papan pencatatan BEI (jumlah total saham & contoh saham),
    atau hingga 15 saham untuk satu papan spesifik jika board_name diisi.
    """
    clean_board = _clean_optional_str(board_name)

    # Mode 1: Papan pencatatan spesifik (maks 15 saham)
    if clean_board:
        board_uri = _map_listing_board(clean_board)
        if board_uri is None:
            return {
                "found": False,
                "board_name": clean_board,
                "message": (
                    f"Papan pencatatan '{clean_board}' tidak dikenali. "
                    "Gunakan: Papan Utama, Papan Pengembangan, Papan Akselerasi, "
                    "Papan Ekonomi Baru, atau Papan Pemantauan Khusus."
                ),
            }

        raw_limit = None if sample_limit in (None, 8) else sample_limit
        single_limit = _clamp_limit(raw_limit, default=15, max_val=15)
        query = SPARQL_PREFIXES + f"""
        SELECT DISTINCT ?ticker ?issuerName
        WHERE {{
            ?share rdf:type ismo:IDXListedShare ;
                   ismo:listedOnBoard {board_uri} ;
                   ismo:tickerSymbol ?ticker .
            OPTIONAL {{
                ?share ismo:issuedBy ?issuer .
                OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
            }}
        }}
        ORDER BY ?ticker
        """
        shares: List[Dict[str, Any]] = []
        seen_tickers: set[str] = set()
        for row in graph.query(query):
            ticker = _local_name(row.ticker)
            if not ticker or ticker in seen_tickers:
                continue
            seen_tickers.add(ticker)
            shares.append(
                _compact_dict(
                    {
                        "tickerSymbol": ticker,
                        "issuerName": _local_name(row.issuerName),
                    }
                )
            )

        shown = shares[:single_limit]
        return {
            "board": board_uri.split(":", 1)[-1],
            "total_shares": len(shares),
            "showing": len(shown),
            "data": shown,
        }

    # Mode 2: Ringkasan seluruh papan pencatatan (maks sample_limit contoh per papan)
    safe_sample = _clamp_limit(sample_limit, default=8, max_val=15)

    # Ambil daftar papan unik (deklarasi ListingBoard + nilai unik listedOnBoard)
    boards_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?board
    WHERE {
        { ?board rdf:type ismo:ListingBoard . }
        UNION
        { ?s ismo:listedOnBoard ?board . }
    }
    """
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    seen_per_board: Dict[str, set[str]] = {}
    for b_row in graph.query(boards_query):
        b_name = _local_name(b_row.board)
        if b_name:
            grouped.setdefault(b_name, [])
            seen_per_board.setdefault(b_name, set())

    # Ambil saham per papan tanpa cross-product UNION (eksekusi <50ms)
    shares_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?board ?ticker ?issuerName
    WHERE {
        ?share rdf:type ismo:IDXListedShare ;
               ismo:listedOnBoard ?board ;
               ismo:tickerSymbol ?ticker .
        OPTIONAL {
            ?share ismo:issuedBy ?issuer .
            OPTIONAL { ?issuer ismo:issuerName ?issuerName . }
        }
    }
    ORDER BY ?board ?ticker
    """
    for row in graph.query(shares_query):
        b_name = _local_name(row.board)
        ticker = _local_name(row.ticker)
        if not b_name or not ticker:
            continue
        grouped.setdefault(b_name, [])
        seen_per_board.setdefault(b_name, set())
        if ticker not in seen_per_board[b_name]:
            seen_per_board[b_name].add(ticker)
            grouped[b_name].append(
                _compact_dict(
                    {
                        "tickerSymbol": ticker,
                        "issuerName": _local_name(row.issuerName),
                    }
                )
            )

    boards_summary: List[Dict[str, Any]] = []
    total_mapped_shares = 0
    for b_name, items in sorted(grouped.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        total_mapped_shares += len(items)
        samples = items[:safe_sample]
        boards_summary.append(
            {
                "board": b_name,
                "total_shares": len(items),
                "showing": len(samples),
                "sample_shares": samples,
            }
        )

    return {
        "total_boards": len(boards_summary),
        "total_mapped_shares": total_mapped_shares,
        "boards": boards_summary,
    }


def get_sharia_screening_criteria(graph: Graph) -> Dict[str, Any]:
    """
    9. Mengambil kriteria seleksi saham syariah OJK (POJK No. 8 Tahun 2025),
    ambang batas rasio keuangan (dari ShariaScreeningRule & OWL Restriction
    xsd:maxInclusive pada ScreenedShariaShare), info DES terkait, serta
    daftar kegiatan usaha terlarang (ProhibitedBusinessActivity & subkelasnya).
    """
    # 1. Ambil aturan screening (POJK_No_8_Tahun_2025 / ShariaScreeningRule)
    rule_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?rule ?regRef ?comment ?maxDebt ?maxNonHalal
    WHERE {
        ?rule rdf:type ismo:ShariaScreeningRule .
        OPTIONAL { ?rule ismo:regulationRef ?regRef . }
        OPTIONAL { ?rule rdfs:comment ?comment . }
        OPTIONAL { ?rule ismo:maxDebtRatioThreshold ?maxDebt . }
        OPTIONAL { ?rule ismo:maxNonHalalRatioThreshold ?maxNonHalal . }
    }
    ORDER BY ?rule
    """
    rules: List[Dict[str, Any]] = []
    for row in graph.query(rule_query):
        max_debt = _to_number_or_str(row.maxDebt)
        max_non_halal = _to_number_or_str(row.maxNonHalal)
        rules.append(
            _compact_dict(
                {
                    "ruleId": _local_name(row.rule),
                    "regulationRef": _local_name(row.regRef),
                    "comment": _local_name(row.comment),
                    "maxDebtRatioThreshold": max_debt,
                    "maxDebtRatioPercent": (
                        f"{round(float(max_debt) * 100, 2):g}%"
                        if isinstance(max_debt, (int, float))
                        else None
                    ),
                    "maxNonHalalRatioThreshold": max_non_halal,
                    "maxNonHalalRatioPercent": (
                        f"{round(float(max_non_halal) * 100, 2):g}%"
                        if isinstance(max_non_halal, (int, float))
                        else None
                    ),
                }
            )
        )

    # 2. Ambil daftar DES OJK yang merujuk aturan screening
    des_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?des ?regRef ?comment ?publisher
    WHERE {
        ?des ismo:screenedUnderRule ?rule .
        OPTIONAL { ?des ismo:regulationRef ?regRef . }
        OPTIONAL { ?des rdfs:comment ?comment . }
        OPTIONAL { ?des ismo:publishedBy ?publisher . }
    }
    ORDER BY ?des
    """
    des_lists: List[Dict[str, Any]] = [
        _compact_dict(
            {
                "desId": _local_name(row.des),
                "regulationRef": _local_name(row.regRef),
                "publishedBy": _local_name(row.publisher),
                "comment": _local_name(row.comment),
            }
        )
        for row in graph.query(des_query)
    ]

    # 3. Ambil batasan OWL Restriction (xsd:maxInclusive) dari ScreenedShariaShare
    restriction_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?prop ?maxVal
    WHERE {
        ismo:ScreenedShariaShare (owl:equivalentClass|owl:intersectionOf|owl:someValuesFrom|rdf:rest|rdf:first)* ?node .
        ?node rdf:type owl:Restriction ;
              owl:onProperty ?prop ;
              owl:someValuesFrom ?dr .
        ?dr owl:withRestrictions ?rlist .
        ?rlist rdf:rest*/rdf:first ?facet .
        ?facet xsd:maxInclusive ?maxVal .
    }
    ORDER BY ?prop
    """
    owl_thresholds: List[Dict[str, Any]] = []
    for row in graph.query(restriction_query):
        val = _to_number_or_str(row.maxVal)
        owl_thresholds.append(
            _compact_dict(
                {
                    "property": _local_name(row.prop),
                    "maxInclusive": val,
                    "maxPercent": (
                        f"{round(float(val) * 100, 2):g}%"
                        if isinstance(val, (int, float))
                        else None
                    ),
                }
            )
        )

    # 4. Ambil seluruh kegiatan usaha terlarang (ProhibitedBusinessActivity & subkelas spesifiknya)
    prohibited_query = SPARQL_PREFIXES + """
    SELECT DISTINCT ?subClass ?activity ?label ?comment
    WHERE {
        ?subClass rdfs:subClassOf ismo:ProhibitedBusinessActivity .
        FILTER(?subClass != ismo:ProhibitedBusinessActivity)
        OPTIONAL {
            ?activity rdf:type ?subClass .
            OPTIONAL { ?activity rdfs:label ?label . }
            OPTIONAL { ?activity rdfs:comment ?comment . }
        }
    }
    ORDER BY ?subClass ?activity
    """
    prohibited_activities: List[Dict[str, Any]] = [
        _compact_dict(
            {
                "categoryClass": _local_name(row.subClass),
                "activity": _local_name(row.activity),
                "label": _local_name(row.label),
                "description": _local_name(row.comment),
            }
        )
        for row in graph.query(prohibited_query)
    ]

    return _compact_dict(
        {
            "screeningRules": rules,
            "owlRatioRestrictions": owl_thresholds,
            "desReferences": des_lists,
            "prohibitedBusinessActivities": prohibited_activities,
        }
    )


def get_sharia_index_constituents(
    graph: Graph,
    index_code: Optional[str] = None,
    limit: Optional[int] = DEFAULT_LIST_LIMIT,
) -> Dict[str, Any]:
    """
    10. Mengambil konstituen saham syariah DES OJK (ismo:listedInDES) pada indeks
    syariah BEI (selaras dengan query SPARQL validasi Protégé).
    - Jika index_code kosong/null: langsung mengembalikan ringkasan semua indeks syariah
      (ISSI & JII) dalam 1 panggilan tool.
    - Jika index_code diisi (mis. 'ISSI', 'JII', 'LQ45', 'IHSG'): mengembalikan daftar
      saham DES OJK pada indeks tersebut dengan label status_des yang eksplisit.
    """
    safe_limit = _clamp_limit(limit, default=DEFAULT_LIST_LIMIT)
    clean_code = _clean_optional_str(index_code)

    # Mode 1: Tanpa filter index_code -> ringkasan per indeks syariah sekaligus (1 tool call)
    if not clean_code:
        summary_query = SPARQL_PREFIXES + """
        SELECT DISTINCT ?ticker ?daftarDES ?namaIndeks
        WHERE {
            ?saham ismo:tickerSymbol ?ticker ;
                   ismo:listedInDES ?daftarDES ;
                   ismo:includedInIndex ?indeks .
            ?indeks rdf:type ismo:ShariaIndex ;
                    rdfs:label ?namaIndeks .
        }
        ORDER BY ?namaIndeks ?ticker
        """

        total_rows = 0
        by_index: Dict[str, Dict[str, Any]] = {}

        for row in graph.query(summary_query):
            ticker = _local_name(row.ticker)
            des_name = _local_name(row.daftarDES)
            idx_name = _local_name(row.namaIndeks)
            if not ticker or not idx_name:
                continue

            total_rows += 1
            bucket = by_index.setdefault(
                idx_name,
                {"des_set": set(), "tickers": []},
            )
            if des_name:
                bucket["des_set"].add(des_name)
            if ticker not in bucket["tickers"]:
                bucket["tickers"].append(ticker)

        summary_list: List[Dict[str, Any]] = []
        for idx_name in sorted(by_index.keys()):
            bucket = by_index[idx_name]
            tickers = bucket["tickers"]
            des_joined = ", ".join(sorted(bucket["des_set"])) or "DES_Periodik_2025_II"
            entry: Dict[str, Any] = {
                "index": idx_name,
                "des_list": des_joined,
                "status_des": f"Terdaftar DES OJK ({des_joined})",
                "total_shares": len(tickers),
            }
            if len(tickers) <= safe_limit:
                entry["tickers"] = tickers
            else:
                entry["sample_tickers"] = tickers[:safe_limit]
            summary_list.append(entry)

        return {
            "note": (
                "Seluruh saham di bawah ini PASTI terdaftar dalam Daftar Efek Syariah "
                "(DES) OJK sekaligus konstituen indeks syariah BEI."
            ),
            "total_rows": total_rows,
            "summary_by_index": summary_list,
        }

    # Mode 2: Filter satu indeks spesifik (mis. ISSI, JII, JII70, LQ45, IHSG)
    norm_code = re.sub(r"^indeks[\s_-]+", "", clean_code, flags=re.IGNORECASE)
    norm_code = _sanitize_sparql_string(norm_code).upper()
    index_type = (
        "ismo:EquityIndex"
        if norm_code in {"LQ45", "IHSG"}
        else "ismo:ShariaIndex"
    )

    detail_query = SPARQL_PREFIXES + f"""
    SELECT DISTINCT ?ticker ?issuerName ?daftarDES ?namaIndeks
    WHERE {{
        ?saham ismo:tickerSymbol ?ticker ;
               ismo:listedInDES ?daftarDES ;
               ismo:includedInIndex ?indeks .
        ?indeks rdf:type {index_type} ;
                rdfs:label ?namaIndeks .
        FILTER(UCASE(STR(?namaIndeks)) = "{norm_code}")
        OPTIONAL {{
            ?saham ismo:issuedBy ?issuer .
            OPTIONAL {{ ?issuer ismo:issuerName ?issuerName . }}
        }}
    }}
    ORDER BY ?ticker
    """

    records: List[Dict[str, Any]] = []
    seen_tickers: set[str] = set()
    for row in graph.query(detail_query):
        ticker = _local_name(row.ticker)
        if not ticker or ticker in seen_tickers:
            continue
        seen_tickers.add(ticker)
        des_name = _local_name(row.daftarDES) or "DES_Periodik_2025_II"
        idx_label = _local_name(row.namaIndeks) or norm_code
        records.append(
            {
                "ticker": ticker,
                "issuerName": _local_name(row.issuerName),
                "index": idx_label,
                "listedInDES": des_name,
                "status_des": f"Terdaftar DES OJK ({des_name})",
            }
        )

    packed = _pack_list_result(records, safe_limit)
    return {
        "note": (
            f"Seluruh saham di bawah ini PASTI terdaftar dalam Daftar Efek Syariah "
            f"(DES) OJK sekaligus konstituen indeks {norm_code}."
        ),
        "index": norm_code,
        **packed,
    }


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


def run_custom_sparql(graph: Graph, sparql_query: str) -> Dict[str, Any]:
    """
    7. Fallback untuk pertanyaan data spesifik di luar 6 tool utama.
    Hanya mengizinkan query SELECT (menolak INSERT, DELETE, DROP, dll.)
    dan mengembalikan format ringkas {total_found, showing, data}.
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

    total_found = 0
    rows_out: List[Dict[str, Any]] = []
    for row in qres:
        total_found += 1
        if len(rows_out) < MAX_CUSTOM_SPARQL_ROWS:
            record: Dict[str, Any] = {}
            for col_idx, var_name in enumerate(var_names):
                record[var_name] = _to_number_or_str(row[col_idx])
            rows_out.append(_compact_dict(record))

    return {
        "total_found": total_found,
        "showing": len(rows_out),
        "data": rows_out,
    }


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
    "get_shares_by_notation_and_mechanism": get_shares_by_notation_and_mechanism,
    "get_listing_boards_summary": get_listing_boards_summary,
    "get_sharia_screening_criteria": get_sharia_screening_criteria,
    "get_sharia_index_constituents": get_sharia_index_constituents,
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
            "description": "Ambil profil lengkap satu saham BEI (papan, mekanisme, status syariah, harga referensi, ARA/ARB, notasi).",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "Kode ticker 4 huruf (mis. BBCA, BRIS).",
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
            "description": "Ambil daftar saham syariah DES OJK yang memiliki notasi khusus BEI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Maksimum hasil (default 15, maks 20).",
                        "default": 15,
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
            "description": "Ambil daftar saham Papan Pemantauan Khusus / Watchlist (atau high-risk saja).",
            "parameters": {
                "type": "object",
                "properties": {
                    "high_risk_only": {
                        "type": ["boolean", "null"],
                        "description": "True untuk hanya HighRiskWatchlistShare.",
                        "default": False,
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Maksimum hasil (default 15, maks 20).",
                        "default": 15,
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
            "description": "Ambil jadwal dan nominal dividen tunai untuk satu ticker saham.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "Kode ticker saham (mis. BBCA, BBRI).",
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
            "description": "Ambil arti resmi dan kategori dari satu kode Notasi Khusus BEI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "notation_code": {
                        "type": "string",
                        "description": "Kode huruf notasi BEI (mis. X, E, F, L).",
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
            "description": "Ambil daftar saham yang memenuhi syarat sesi Pre-Opening BEI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Maksimum hasil (default 15, maks 20).",
                        "default": 15,
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_shares_by_notation_and_mechanism",
            "description": "Ambil daftar saham berdasarkan notasi khusus (OR) dan/atau mekanisme perdagangan (FCA/Continuous).",
            "parameters": {
                "type": "object",
                "properties": {
                    "notation_codes": {
                        "type": ["array", "null"],
                        "items": {"type": "string"},
                        "description": "Daftar kode notasi logika OR (opsional, mis. ['X','E','L']).",
                    },
                    "mechanism": {
                        "type": ["string", "null"],
                        "description": 'Filter mekanisme: Full Call Auction/FCA atau Continuous Auction (kosongkan atau isi "" jika ingin menampilkan semua).',
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Maksimum hasil (default 15, maks 20).",
                        "default": 15,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_listing_boards_summary",
            "description": "Ambil ringkasan jumlah dan contoh saham per Papan Pencatatan BEI, atau daftar saham satu papan spesifik.",
            "parameters": {
                "type": "object",
                "properties": {
                    "board_name": {
                        "type": ["string", "null"],
                        "description": 'Nama papan opsional seperti Papan Utama/Akselerasi/Pengembangan (kosongkan atau isi "" jika ingin menampilkan semua).',
                    },
                    "sample_limit": {
                        "type": ["integer", "null"],
                        "description": "Jumlah contoh saham per papan (default 8; maks 15 untuk papan spesifik).",
                        "default": 8,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sharia_screening_criteria",
            "description": "Ambil kriteria seleksi saham syariah OJK (POJK No. 8 Tahun 2025), ambang batas rasio keuangan, dan kegiatan usaha terlarang.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sharia_index_constituents",
            "description": "Ambil ringkasan sekaligus (ISSI & JII) atau daftar saham DES OJK (ismo:listedInDES) pada indeks syariah/BEI.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index_code": {
                        "type": ["string", "null"],
                        "description": 'Kode indeks opsional seperti ISSI, JII, LQ45, atau IHSG (kosongkan atau isi "" jika ingin menampilkan semua ringkasan indeks syariah sekaligus).',
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "description": "Maksimum contoh ticker yang ditampilkan (default 15, maks 20).",
                        "default": 15,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_custom_sparql",
            "description": "Fallback query SPARQL SELECT read-only ke graf ISMO (prefix ismo: otomatis tersedia).",
            "parameters": {
                "type": "object",
                "properties": {
                    "sparql_query": {
                        "type": "string",
                        "description": "Query SPARQL SELECT valid terhadap kelas/properti ismo:*.",
                    }
                },
                "required": ["sparql_query"],
            },
        },
    },
]
