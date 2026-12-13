from __future__ import annotations

import argparse
import logging
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

import pandas as pd
from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.term import Node

# ==============================================================================
# KONFIGURASI NAMESPACE & PATH DEFAULT
# ==============================================================================

ISMO_URI = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
ISMO = Namespace(ISMO_URI)

FIBO_CB = Namespace("https://spec.edmcouncil.org/fibo/ontology/BE/LegalEntities/CorporateBodies/")
FIBO_FI = Namespace("https://spec.edmcouncil.org/fibo/ontology/FBC/FinancialInstruments/FinancialInstruments/")
FIBO_EQ = Namespace("https://spec.edmcouncil.org/fibo/ontology/SEC/Equities/EquityInstruments/")
FIBO_ACT = Namespace("https://spec.edmcouncil.org/fibo/ontology/CAE/CorporateEvents/CorporateActions/")
FIBO_LST = Namespace("https://spec.edmcouncil.org/fibo/ontology/SEC/Securities/SecuritiesListings/")
FIBO_CLS = Namespace("https://spec.edmcouncil.org/fibo/ontology/FND/Arrangements/ClassificationSchemes/")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_TTL = PROJECT_ROOT / "Ontology" / "ismo.ttl"
DEFAULT_EXCEL_PATH = PROJECT_ROOT / "Data" / "Excel" / "ISMO_Daftar_Istilah_Lengkap.xlsx"
DEFAULT_OUTPUT_TTL = PROJECT_ROOT / "Ontology" / "ismo_populated.ttl"

# Individual konstan yang sudah ada di ontologi
DES_PERIODIK = ISMO.DES_Periodik_2025_II
PRICE_EFFECT_EX_DIV = ISMO.Efek_Penyesuaian_ExDividend
DEFAULT_BUSINESS_ACTIVITY = ISMO.Usaha_Halal_Umum

# Tipe dasar yang dipakai individual existing (meniru pola ismo.ttl)
SHARE_BASE_TYPES = [
    ISMO.IDXListedShare, ISMO.EquitySecurity, ISMO.FinancialInstrument,
    FIBO_FI.FinancialInstrument, FIBO_EQ.CommonShare, FIBO_LST.ListedSecurity,
]
ISSUER_BASE_TYPES = [
    ISMO.ListedIssuer, ISMO.MarketParticipant, FIBO_CB.StockCorporation, FIBO_FI.Issuer,
]
DIVIDEND_BASE_TYPES = [ISMO.DividendAction, ISMO.CorporateAction, FIBO_ACT.CorporateAction]
NOTATION_BASE_TYPES = [ISMO.SpecialNotation, ISMO.RegulatoryClassification, FIBO_CLS.Classifier]
SECTOR_BASE_TYPES = [ISMO.IDXICSector, ISMO.RegulatoryClassification, FIBO_CLS.Classifier]

MONTH_MAP: Dict[str, int] = {
    "jan": 1, "januari": 1, "january": 1, "feb": 2, "februari": 2, "february": 2,
    "mar": 3, "maret": 3, "march": 3, "apr": 4, "april": 4, "mei": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6, "jul": 7, "juli": 7, "july": 7,
    "agu": 8, "agt": 8, "agustus": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "okt": 10, "oktober": 10, "oct": 10, "october": 10,
    "nov": 11, "nop": 11, "november": 11, "nopember": 11,
    "des": 12, "desember": 12, "dec": 12, "december": 12,
}

# Pemetaan "Kategori Peringatan" -> kelas notasi (dipakai hanya jika kolom 'Kelas Notasi' kosong)
NOTATION_CATEGORY_FALLBACK = [
    (("pailit", "pkpu", "kepailitan"), ISMO.BankruptcyOrPKPUNotation),
    (("keuangan", "audit"), ISMO.FinancialDistressNotation),
    (("kepatuhan", "pelaporan", "pencatatan"), ISMO.ComplianceReportingNotation),
    (("sanksi", "hukum"), ISMO.RegulatorySanctionNotation),
    (("suara multipel", "ekonomi baru", "struktur saham"), ISMO.MultiVotingOrNewEconNotation),
    (("pemantauan khusus", "fca"), ISMO.SpecialMonitoringNotation),
]

logging.basicConfig(level=logging.INFO, format="%(levelname)-8s | %(message)s")
logger = logging.getLogger("ismo_populator")


# ==============================================================================
# HELPER UTILITAS, SANITASI & PARSING
# ==============================================================================

def sanitize_uri_part(text: str) -> str:
    """Mengubah spasi dan karakter khusus menjadi '_' yang aman untuk URI."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", text.strip())
    return re.sub(r"_+", "_", cleaned).strip("_")


def clean_str(value: object) -> Optional[str]:
    """Nilai sel pandas -> string rapi, atau None jika kosong/NaN."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "-", "n/a", "nat"}:
        return None
    return text


def split_list(value: object) -> List[str]:
    """'E, L, Y' -> ['E', 'L', 'Y'] (kosong -> [])."""
    text = clean_str(value)
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def short_name(node: Node) -> str:
    s = str(node)
    return f"ismo:{s[len(ISMO_URI):]}" if s.startswith(ISMO_URI) else s


def to_ismo_uri(local_name: Optional[str]) -> Optional[URIRef]:
    """'Papan_Utama' / 'ismo:Papan_Utama' -> URIRef ISMO."""
    if not local_name:
        return None
    local_name = local_name.split(":", 1)[1] if local_name.startswith("ismo:") else local_name
    return ISMO[local_name]


def parse_datetime_literal(value: object) -> Optional[Literal]:
    """Sel tanggal Excel / ISO / '09 Des 1997' / 'DD-MM-YYYY' -> Literal xsd:dateTime."""
    try:
        if value is None or pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass

    def lit(dt: datetime) -> Literal:
        return Literal(f"{dt.strftime('%Y-%m-%d')}T00:00:00", datatype=XSD.dateTime)

    if isinstance(value, (pd.Timestamp, datetime)):
        return lit(value)

    text = clean_str(value)
    if not text:
        return None

    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        return lit(datetime(int(m[1]), int(m[2]), int(m[3])))

    m = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", text)
    if m and MONTH_MAP.get(m[2].lower()):
        return lit(datetime(int(m[3]), MONTH_MAP[m[2].lower()], int(m[1])))

    m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", text)
    if m:
        return lit(datetime(int(m[3]), int(m[2]), int(m[1])))

    try:
        return lit(pd.to_datetime(text))
    except Exception:
        logger.warning("Gagal mem-parsing tanggal: '%s'", text)
        return None


def to_decimal(value: object) -> Optional[Decimal]:
    text = clean_str(value)
    if text is None:
        return None
    try:
        return Decimal(text.replace(",", "") if re.match(r"^\d{1,3}(,\d{3})+(\.\d+)?$", text) else text)
    except InvalidOperation:
        logger.warning("Angka tidak valid: '%s'", text)
        return None


def decimal_literal(num: Decimal) -> Literal:
    """xsd:decimal dengan bentuk leksikal kanonik ('23' -> '23.0'), sama dengan hasil parse Turtle."""
    text = format(num, "f")
    if "." not in text:
        text += ".0"
    return Literal(text, datatype=XSD.decimal)


def number_literal(value: object) -> Optional[Literal]:
    """Angka bulat -> xsd:integer (seperti dividen existing), selain itu xsd:decimal."""
    num = to_decimal(value)
    if num is None:
        return None
    if num == num.to_integral_value():
        return Literal(int(num), datatype=XSD.integer)
    return decimal_literal(num)


def string_literal(text: Optional[str]) -> Optional[Literal]:
    """Literal polos (sama dengan gaya Protégé di ismo.ttl; setara xsd:string di RDF 1.1)."""
    return Literal(text) if text else None


# ==============================================================================
# POPULATOR: SEMUA PENULISAN GRAPH LEWAT SATU PINTU AGAR ATURAN PROTEKSI KONSISTEN
# ==============================================================================

class Populator:
    def __init__(self, g: Graph, fill_missing: bool = False):
        self.g = g
        self.fill_missing = fill_missing

        self.original: Set[Tuple[Node, Node, Node]] = set(g)
        self.existing: Set[URIRef] = {
            s for s in g.subjects(RDF.type, OWL.NamedIndividual) if isinstance(s, URIRef)
        }
        # (subjek, predikat) milik individual existing SEBELUM proses dimulai
        self.orig_sp: Set[Tuple[URIRef, URIRef]] = {
            (s, p) for s, p, _ in self.original if s in self.existing and isinstance(s, URIRef)
        }
        self.created: Set[URIRef] = set()
        self.blocked_existing = 0
        self.fill_counter: Counter = Counter()
        self.touched_existing: Set[URIRef] = set()
        self.skipped_existing: Set[URIRef] = set()
        self.class_counter: Counter = Counter()

    # --- pencarian ---------------------------------------------------------
    def known(self, uri: URIRef) -> bool:
        """Apakah individual ini ada (existing atau baru dibuat)."""
        return uri in self.existing or uri in self.created

    def is_class(self, uri: URIRef) -> bool:
        return (uri, RDF.type, OWL.Class) in self.g

    # --- penulisan ---------------------------------------------------------
    def new_individual(self, uri: URIRef, types: Iterable[URIRef], counter_key: str) -> bool:
        """Membuat individual baru. Mengembalikan False (tanpa mengubah graph) bila sudah ada."""
        if uri in self.existing:
            self.skipped_existing.add(uri)
            return False
        if uri in self.created:
            return False
        self.g.add((uri, RDF.type, OWL.NamedIndividual))
        for t in types:
            self.g.add((uri, RDF.type, t))
        self.created.add(uri)
        self.class_counter[counter_key] += 1
        return True

    def add(self, s: URIRef, p: URIRef, o: Optional[Node], functional: bool = False) -> bool:
        """
        Menambah satu triple dengan aturan proteksi:
          - subjek existing + mode strict      -> DITOLAK
          - subjek existing + --fill-missing   -> hanya jika predikat itu kosong sebelumnya
          - subjek baru + FunctionalProperty   -> hanya jika belum punya nilai
        """
        if o is None:
            return False
        if s in self.existing:
            if not self.fill_missing:
                self.blocked_existing += 1
                self.skipped_existing.add(s)
                return False
            if (s, p) in self.orig_sp:
                return False
            if functional and (s, p, None) in self.g:
                return False
            if (s, p, o) in self.g:
                return False
            self.g.add((s, p, o))
            self.fill_counter[short_name(p)] += 1
            self.touched_existing.add(s)
            return True

        if functional and (s, p, None) in self.g:
            return False
        if (s, p, o) in self.g:
            return False
        self.g.add((s, p, o))
        return True

    def ref(self, uri: Optional[URIRef], what: str, context: str) -> Optional[URIRef]:
        """Validasi bahwa individual yang dirujuk memang ada; kalau tidak, log dan kembalikan None."""
        if uri is None:
            return None
        if not self.known(uri):
            logger.warning("%s '%s' tidak ada di ontologi (%s) -> relasi dilewati.", what, short_name(uri), context)
            return None
        return uri


# ==============================================================================
# POPULASI PER SHEET
# ==============================================================================

def notation_class(row: pd.Series, pop: Populator) -> URIRef:
    cls_name = clean_str(row.get("Kelas Notasi"))
    if cls_name and pop.is_class(ISMO[cls_name]):
        return ISMO[cls_name]
    category = (clean_str(row.get("Kategori Peringatan")) or "").lower()
    for keywords, cls in NOTATION_CATEGORY_FALLBACK:
        if any(k in category for k in keywords):
            return cls
    logger.warning("Kelas notasi tidak dikenali (kode %s) -> ismo:SpecialNotation", clean_str(row.get("Kode")))
    return ISMO.SpecialNotation


def populate_notasi(pop: Populator, df: pd.DataFrame) -> None:
    logger.info("Memproses sheet 'Notasi_Khusus' (%d baris)...", len(df))
    for _, row in df.iterrows():
        code = clean_str(row.get("Kode"))
        if not code:
            continue
        uri = to_ismo_uri(clean_str(row.get("URI Notasi"))) or ISMO[f"Notasi_{sanitize_uri_part(code)}"]
        meaning = clean_str(row.get("Arti Resmi Notasi Khusus (IDX)"))
        if pop.new_individual(uri, [notation_class(row, pop), *NOTATION_BASE_TYPES], "SpecialNotation"):
            pop.add(uri, ISMO.notationCode, string_literal(code), functional=True)
            pop.add(uri, ISMO.notationMeaning, string_literal(meaning), functional=True)
        else:
            pop.add(uri, ISMO.notationMeaning, string_literal(meaning), functional=True)  # hanya efektif di --fill-missing


def populate_sektor(pop: Populator, df: pd.DataFrame) -> None:
    logger.info("Memproses sheet 'Sektor_IDX_IC' (%d baris)...", len(df))
    for _, row in df.iterrows():
        uri = to_ismo_uri(clean_str(row.get("URI Sektor")))
        label = clean_str(row.get("Sektor IDX-IC"))
        if uri is None or label is None:
            continue
        code = clean_str(row.get("Kode"))
        desc = clean_str(row.get("Deskripsi"))
        comment = " ".join(x for x in [f"Kode IDX-IC: {code}." if code else None, desc] if x) or None

        if pop.new_individual(uri, SECTOR_BASE_TYPES, "IDXICSector"):
            pop.add(uri, RDFS.label, string_literal(label), functional=True)
            pop.add(uri, RDFS.comment, string_literal(comment), functional=True)
        else:
            pop.add(uri, RDFS.label, string_literal(label), functional=True)  # no-op kecuali --fill-missing


def issuer_class(type_name: Optional[str], pop: Populator) -> URIRef:
    if type_name and pop.is_class(ISMO[type_name]) and type_name in {"ShariaIssuer", "ConventionalIssuer", "ListedIssuer"}:
        return ISMO[type_name]
    return ISMO.ListedIssuer


def populate_saham(pop: Populator, df: pd.DataFrame) -> None:
    logger.info("Memproses sheet 'Master_Saham' (%d baris)...", len(df))

    for _, row in df.iterrows():
        ticker = clean_str(row.get("Ticker"))
        if not ticker:
            continue
        ticker = ticker.upper()
        t_clean = sanitize_uri_part(ticker)
        ctx = f"saham {ticker}"

        share_uri = to_ismo_uri(clean_str(row.get("URI Saham"))) or ISMO[f"{t_clean}_Share"]
        issuer_uri = to_ismo_uri(clean_str(row.get("URI Emiten"))) or ISMO[f"PT_{t_clean}"]

        issuer_name = clean_str(row.get("Nama Emiten"))
        display_code = clean_str(row.get("Kode Tampil")) or ticker
        in_des = (clean_str(row.get("Masuk DES OJK")) or "").lower() == "ya"

        # ---- Sektor & kegiatan usaha (rujukan harus ada) ----
        sector_uri = pop.ref(to_ismo_uri(clean_str(row.get("Sektor IDX-IC"))), "Sektor", ctx)
        activity_uri = pop.ref(
            to_ismo_uri(clean_str(row.get("Kegiatan Usaha"))) or DEFAULT_BUSINESS_ACTIVITY, "Kegiatan usaha", ctx
        )

        # ---- Emiten ----
        issuer_cls = issuer_class(clean_str(row.get("Tipe Emiten")), pop)
        created_issuer = False
        if issuer_uri not in pop.existing:
            opposite = ISMO.ConventionalIssuer if issuer_cls == ISMO.ShariaIssuer else ISMO.ShariaIssuer
            if (issuer_uri, RDF.type, opposite) in pop.g:
                logger.warning("Konflik disjoint dicegah pada %s", short_name(issuer_uri))
                issuer_cls = ISMO.ListedIssuer
            created_issuer = pop.new_individual(issuer_uri, [issuer_cls, *ISSUER_BASE_TYPES], "ListedIssuer")
        pop.add(issuer_uri, ISMO.issuerName, string_literal(issuer_name), functional=True)
        pop.add(issuer_uri, ISMO.belongsToSector, sector_uri, functional=True)
        pop.add(issuer_uri, ISMO.conductsBusinessActivity, activity_uri)
        pop.add(issuer_uri, ISMO.issuesShare, share_uri)

        # ---- Saham ----
        types = list(SHARE_BASE_TYPES) + ([ISMO.ShariaCompliantShare] if in_des else [])
        pop.new_individual(share_uri, types, "IDXListedShare")

        pop.add(share_uri, ISMO.tickerSymbol, string_literal(ticker), functional=True)
        pop.add(share_uri, ISMO.displayCode, string_literal(display_code), functional=True)
        pop.add(share_uri, ISMO.issuedBy, issuer_uri, functional=True)
        pop.add(share_uri, ISMO.listingDate, parse_datetime_literal(row.get("Tanggal Pencatatan")), functional=True)
        pop.add(share_uri, ISMO.listedOnBoard,
                pop.ref(to_ismo_uri(clean_str(row.get("Papan"))), "Papan", ctx), functional=True)
        pop.add(share_uri, ISMO.tradedWithMechanism,
                pop.ref(to_ismo_uri(clean_str(row.get("Mekanisme Perdagangan"))), "Mekanisme", ctx))

        price = to_decimal(row.get("Harga Referensi (Rp)"))
        if price is not None:
            pop.add(share_uri, ISMO.referencePrice, decimal_literal(price))

        for code in split_list(row.get("Notasi")):
            notation = pop.ref(ISMO[f"Notasi_{sanitize_uri_part(code.upper())}"], "Notasi", ctx)
            pop.add(share_uri, ISMO.hasSpecialNotation, notation)

        for idx_name in split_list(row.get("Indeks")):
            pop.add(share_uri, ISMO.includedInIndex, pop.ref(to_ismo_uri(idx_name), "Indeks", ctx))

        if in_des:
            pop.add(share_uri, ISMO.listedInDES, pop.ref(DES_PERIODIK, "Daftar DES", ctx))


def populate_dividen(pop: Populator, df: pd.DataFrame) -> None:
    logger.info("Memproses sheet 'Dividen' (%d baris)...", len(df))
    ex_dates_by_share: Dict[URIRef, Set[str]] = {}

    def existing_ex_dates(share: URIRef) -> Set[str]:
        if share not in ex_dates_by_share:
            dates: Set[str] = set()
            for action in pop.g.objects(share, ISMO.hasCorporateAction):
                if (share, ISMO.hasCorporateAction, action) in pop.original:
                    dates.update(str(d) for d in pop.g.objects(action, ISMO.exDate))
            ex_dates_by_share[share] = dates
        return ex_dates_by_share[share]

    duplicate_skipped = 0
    for _, row in df.iterrows():
        div_uri = to_ismo_uri(clean_str(row.get("URI Dividen")))
        ticker = (clean_str(row.get("Ticker")) or "").upper()
        share_uri = to_ismo_uri(clean_str(row.get("URI Saham"))) or ISMO[f"{sanitize_uri_part(ticker)}_Share"]
        if div_uri is None:
            continue
        if div_uri in pop.existing:
            pop.skipped_existing.add(div_uri)
            continue
        if not pop.known(share_uri):
            logger.warning("Dividen %s dilewati: saham %s tidak ada.", short_name(div_uri), short_name(share_uri))
            continue

        ex_lit = parse_datetime_literal(row.get("Ex Date"))
        if share_uri in pop.existing:
            if not pop.fill_missing:
                pop.skipped_existing.add(share_uri)
                continue  # strict: tidak boleh menambah relasi pada saham existing
            if ex_lit is not None and str(ex_lit) in existing_ex_dates(share_uri):
                duplicate_skipped += 1
                logger.info("Dividen %s dilewati: saham sudah punya dividen dengan ex-date sama.", short_name(div_uri))
                continue

        type_name = clean_str(row.get("Jenis Dividen")) or "CashDividend"
        div_cls = ISMO[type_name] if pop.is_class(ISMO[type_name]) else ISMO.CashDividend
        fiscal = clean_str(row.get("Tahun Fiskal"))
        comment = f"Dividen tunai {ticker} tahun buku {fiscal}." if fiscal else None

        pop.new_individual(div_uri, [div_cls, *DIVIDEND_BASE_TYPES], "DividendAction")
        pop.add(div_uri, ISMO.cumDate, parse_datetime_literal(row.get("Cum Date")), functional=True)
        pop.add(div_uri, ISMO.exDate, ex_lit, functional=True)
        pop.add(div_uri, ISMO.recordingDate, parse_datetime_literal(row.get("Recording Date")), functional=True)
        pop.add(div_uri, ISMO.paymentDate, parse_datetime_literal(row.get("Payment Date")), functional=True)
        pop.add(div_uri, ISMO.dividendPerShareIDR, number_literal(row.get("Dividen per Saham (Rp)")), functional=True)
        pop.add(div_uri, ISMO.totalCashDividendIDR, number_literal(row.get("Total Dividen Tunai (Rp)")), functional=True)
        pop.add(div_uri, ISMO.triggersPriceEffect, PRICE_EFFECT_EX_DIV)
        pop.add(div_uri, RDFS.comment, string_literal(comment))
        pop.add(share_uri, ISMO.hasCorporateAction, div_uri)

    if duplicate_skipped:
        logger.info("Dividen duplikat (ex-date sama dengan dividen existing) dilewati: %d", duplicate_skipped)


# ==============================================================================
# VALIDASI INTEGRITAS
# ==============================================================================

def validate_graph_integrity(pop: Populator) -> Set[Tuple[Node, Node, Node]]:
    """Mengembalikan himpunan triple baru; melempar AssertionError jika ada pelanggaran."""
    g = pop.g
    current = set(g)

    # 1) Tidak ada triple asli yang hilang
    removed = pop.original - current
    if removed:
        raise AssertionError(f"{len(removed)} triple asli hilang dari graph!")
    added = current - pop.original

    # 2) Penambahan pada individual existing hanya boleh di mode fill-missing & pada predikat kosong
    for s, p, o in added:
        if s in pop.existing:
            if not pop.fill_missing:
                raise AssertionError(f"Strict mode dilanggar: triple baru pada individual existing {short_name(s)}")
            if (s, p) in pop.orig_sp:
                raise AssertionError(
                    f"Predikat {short_name(p)} milik {short_name(s)} sudah terisi, tidak boleh ditambah"
                )
            if p == RDF.type:
                raise AssertionError(f"Tipe individual existing {short_name(s)} tidak boleh diubah")

    # 3) Semua subjek baru harus NamedIndividual
    new_subjects = {s for s, _, _ in added if s not in pop.existing}
    for s in new_subjects:
        if isinstance(s, BNode):
            raise AssertionError("Ditemukan blank node baru yang tidak diharapkan")
        if (s, RDF.type, OWL.NamedIndividual) not in g:
            raise AssertionError(f"Subjek baru {short_name(s)} tidak bertipe owl:NamedIndividual")

    # 4) FunctionalProperty: maksimal 1 nilai per subjek
    violations = []
    for prop in set(g.subjects(RDF.type, OWL.FunctionalProperty)):
        values: Dict[Node, Set[Node]] = {}
        for s, o in g.subject_objects(prop):
            values.setdefault(s, set()).add(o)
        violations += [(s, prop, v) for s, v in values.items() if len(v) > 1]
    if violations:
        raise AssertionError(f"{len(violations)} pelanggaran owl:FunctionalProperty, contoh: {violations[:3]}")

    # 5) Disjoint ShariaIssuer vs ConventionalIssuer
    overlap = set(g.subjects(RDF.type, ISMO.ShariaIssuer)) & set(g.subjects(RDF.type, ISMO.ConventionalIssuer))
    if overlap:
        raise AssertionError(f"Konflik disjoint ShariaIssuer/ConventionalIssuer: {overlap}")

    return added


def log_summary(pop: Populator, triples_before: int, triples_after: int, output_path: Optional[Path], dry_run: bool) -> None:
    sep = "=" * 72
    logger.info(sep)
    logger.info("RINGKASAN POPULASI ONTOLOGI ISMO%s", "  [DRY-RUN: tidak ada file ditulis]" if dry_run else "")
    logger.info(sep)
    logger.info("Mode                      : %s", "fill-missing (isi atribut kosong existing)" if pop.fill_missing else "strict (individual existing read-only)")
    if output_path:
        logger.info("File output               : %s", output_path)
    logger.info("Triple sebelum / sesudah  : %d -> %d (+%d)", triples_before, triples_after, triples_after - triples_before)
    logger.info("Existing individuals      : %d (tidak ada satu pun yang dihapus/ditimpa)", len(pop.existing))
    logger.info("Existing yang dilewati    : %d individual", len(pop.skipped_existing))
    sample = sorted(short_name(u) for u in pop.skipped_existing)[:12]
    if sample:
        logger.info("  Sampel                  : %s%s", ", ".join(sample), " ..." if len(pop.skipped_existing) > 12 else "")
    if pop.fill_missing:
        logger.info("Existing yang diisi       : %d individual, %d triple", len(pop.touched_existing), sum(pop.fill_counter.values()))
        for pred, n in pop.fill_counter.most_common():
            logger.info("  - %-26s: %d", pred, n)
    else:
        logger.info("Upaya menambah ke individual existing yang ditolak (strict): %d", pop.blocked_existing)
    logger.info("Individual BARU           : %d", len(pop.created))
    for cls_name, n in pop.class_counter.most_common():
        logger.info("  - %-22s: %d", cls_name, n)
    logger.info(sep)


# ==============================================================================
# PIPELINE UTAMA
# ==============================================================================

def read_sheets(excel_path: Path) -> Dict[str, pd.DataFrame]:
    required = ["Notasi_Khusus", "Sektor_IDX_IC", "Master_Saham", "Dividen"]
    xl = pd.ExcelFile(excel_path, engine="openpyxl")
    missing = [s for s in required if s not in xl.sheet_names]
    if missing:
        raise ValueError(
            f"Sheet berikut tidak ada di {excel_path.name}: {missing}. "
            f"Jalankan ulang generate_daftar_istilah.py versi terbaru."
        )
    # keep_default_na=False: ticker seperti 'NA'/'NAN' tidak boleh dibaca sebagai kosong
    return {s: xl.parse(s, dtype=object, keep_default_na=False, na_values=[""]) for s in required}


def serialize_delta(added: Set[Tuple[Node, Node, Node]], base_graph: Graph) -> str:
    delta = Graph()
    delta.bind("ismo", ISMO, override=True)
    for prefix, ns in base_graph.namespaces():
        if prefix and str(ns).startswith(("https://spec.edmcouncil.org", str(OWL), str(RDFS), str(XSD))):
            delta.bind(prefix, ns, override=True)
    for triple in added:
        delta.add(triple)
    return delta.serialize(format="turtle")


def verify_written_file(path: Path, expected: Graph) -> None:
    """Parse ulang file output & bandingkan seluruh triple non-blank-node dengan graph di memori."""
    check = Graph()
    check.parse(str(path), format="turtle")

    def plain(graph: Graph) -> Set[Tuple[Node, Node, Node]]:
        return {t for t in graph if not any(isinstance(x, BNode) for x in t)}

    if len(check) != len(expected) or plain(check) != plain(expected):
        raise AssertionError("File output tidak konsisten dengan graph di memori setelah di-parse ulang!")


def run_population(input_ttl: Path, excel_path: Path, output_ttl: Path, fill_missing: bool, dry_run: bool) -> None:
    if not input_ttl.exists():
        raise FileNotFoundError(f"File ontologi tidak ditemukan: {input_ttl}")
    if not excel_path.exists():
        raise FileNotFoundError(f"File Excel tidak ditemukan: {excel_path}")
    if output_ttl.resolve() == input_ttl.resolve():
        raise ValueError("Output tidak boleh sama dengan input; ismo.ttl asli tidak boleh ditimpa.")

    logger.info("Memuat ontologi existing: %s", input_ttl)
    g = Graph()
    g.parse(str(input_ttl), format="turtle")
    triples_before = len(g)

    pop = Populator(g, fill_missing=fill_missing)
    logger.info("Ontologi dimuat: %d triple, %d existing NamedIndividuals dilindungi.", triples_before, len(pop.existing))

    logger.info("Membaca workbook Excel: %s", excel_path)
    sheets = read_sheets(excel_path)

    # Urutan penting: rujukan (sektor, notasi) harus ada sebelum saham & dividen
    populate_sektor(pop, sheets["Sektor_IDX_IC"])
    populate_notasi(pop, sheets["Notasi_Khusus"])
    populate_saham(pop, sheets["Master_Saham"])
    populate_dividen(pop, sheets["Dividen"])

    added = validate_graph_integrity(pop)
    logger.info("Validasi integritas lolos: 0 triple hilang, 0 pelanggaran FunctionalProperty, 0 konflik disjoint.")

    if not dry_run:
        original_bytes = input_ttl.read_bytes()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        header = (
            "\n\n#################################################################\n"
            f"#    ISMO population block - generated {stamp}\n"
            f"#    Source  : {excel_path.name}\n"
            f"#    Mode    : {'fill-missing' if fill_missing else 'strict'} | triple baru: {len(added)}\n"
            "#    Blok ini hanya MENAMBAH triple; isi di atasnya identik dengan ismo.ttl asli.\n"
            "#################################################################\n\n"
        )
        output_ttl.parent.mkdir(parents=True, exist_ok=True)
        with open(output_ttl, "wb") as fh:
            fh.write(original_bytes)
            if not original_bytes.endswith(b"\n"):
                fh.write(b"\n")
            fh.write(header.encode("utf-8"))
            fh.write(serialize_delta(added, g).encode("utf-8"))
        verify_written_file(output_ttl, g)
        logger.info("Verifikasi parse-ulang file output: OK")

    log_summary(pop, triples_before, len(g), None if dry_run else output_ttl, dry_run)


def resolve_path(path_arg: Optional[str], default_path: Path, fallback_name: str) -> Path:
    """Resolusi path dari CLI arg, default repo path, atau current working directory."""
    if path_arg:
        return Path(path_arg).resolve()
    if default_path.exists():
        return default_path
    cwd_candidate = Path.cwd() / fallback_name
    if cwd_candidate.exists():
        return cwd_candidate
    return default_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Populasi ontologi ISMO (ismo.ttl) dari Excel ISMO_Daftar_Istilah_Lengkap.xlsx."
    )
    parser.add_argument("--input", default=None, help=f"Ontologi input ismo.ttl (default: {DEFAULT_INPUT_TTL})")
    parser.add_argument("--excel", default=None, help=f"Excel dataset (default: {DEFAULT_EXCEL_PATH})")
    parser.add_argument("--output", default=None, help=f"Ontologi output (default: {DEFAULT_OUTPUT_TTL})")
    parser.add_argument(
        "--fill-missing", action="store_true",
        help="Isi atribut yang KOSONG pada individual existing (tidak pernah menimpa nilai yang ada)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Jalankan & validasi tanpa menulis file output")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_ttl = resolve_path(args.input, DEFAULT_INPUT_TTL, "ismo.ttl")
    excel_path = resolve_path(args.excel, DEFAULT_EXCEL_PATH, "ISMO_Daftar_Istilah_Lengkap.xlsx")
    output_ttl = Path(args.output).resolve() if args.output else DEFAULT_OUTPUT_TTL
    run_population(input_ttl, excel_path, output_ttl, fill_missing=args.fill_missing, dry_run=args.dry_run)


if __name__ == "__main__":
    main()