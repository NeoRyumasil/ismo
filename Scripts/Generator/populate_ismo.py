#!/usr/bin/env python3
"""
ISMO Ontology Population Script
===============================
Membaca dataset dari file Excel `ISMO_Daftar_Istilah_Lengkap.xlsx` dan
mengonversinya menjadi OWL NamedIndividuals ke dalam ontologi existing `ismo.ttl`,
lalu menyimpannya ke `ismo_populated.ttl` tanpa mengubah TBox maupun ABox existing.

Dependensi:
    pip install pandas openpyxl rdflib
"""

from __future__ import annotations

import argparse
import logging
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterable, Optional, Set, Tuple

import pandas as pd
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.term import Node

# ==============================================================================
# KONFIGURASI NAMESPACE & PATH DEFAULT
# ==============================================================================

ISMO_URI = "http://www.semanticweb.org/ismo/ontologies/2026/ismo#"
ISMO = Namespace(ISMO_URI)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT_TTL = PROJECT_ROOT / "Ontology" / "ismo.ttl"
DEFAULT_EXCEL_PATH = PROJECT_ROOT / "Data" / "Excel" / "ISMO_Daftar_Istilah_Lengkap.xlsx"
DEFAULT_OUTPUT_TTL = PROJECT_ROOT / "Ontology" / "ismo_populated.ttl"

# Pemetaan bulan Indonesia & Inggris -> nomor bulan (1..12)
MONTH_MAP: Dict[str, int] = {
    "jan": 1, "januari": 1, "january": 1,
    "feb": 2, "februari": 2, "february": 2,
    "mar": 3, "maret": 3, "march": 3,
    "apr": 4, "april": 4,
    "mei": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7,
    "agu": 8, "agt": 8, "agustus": 8, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "okt": 10, "oktober": 10, "oct": 10, "october": 10,
    "nov": 11, "nop": 11, "november": 11, "nopember": 11,
    "des": 12, "desember": 12, "dec": 12, "december": 12,
}

# Pemetaan Papan Pencatatan -> Individual ListingBoard di ISMO
BOARD_MAP: Dict[str, URIRef] = {
    "utama": ISMO.Papan_Utama,
    "papan utama": ISMO.Papan_Utama,
    "pengembangan": ISMO.Papan_Pengembangan,
    "papan pengembangan": ISMO.Papan_Pengembangan,
    "akselerasi": ISMO.Papan_Akselerasi,
    "papan akselerasi": ISMO.Papan_Akselerasi,
    "ekonomi baru": ISMO.Papan_Ekonomi_Baru,
    "papan ekonomi baru": ISMO.Papan_Ekonomi_Baru,
    "pemantauan khusus": ISMO.Papan_Pemantauan_Khusus,
    "papan pemantauan khusus": ISMO.Papan_Pemantauan_Khusus,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)-8s | %(message)s",
)
logger = logging.getLogger("ismo_populator")


# ==============================================================================
# HELPER FUNGSI UTILITAS, SANITASI & PARSING
# ==============================================================================

def sanitize_uri_part(text: str) -> str:
    """Mengubah spasi dan karakter khusus menjadi underscore '_' yang aman untuk URI."""
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", text.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned


def clean_str(value: object) -> Optional[str]:
    """Membersihkan nilai sel pandas menjadi string rapi, atau None jika kosong/NaN."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if pd.isna(value):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "-", "n/a"}:
        return None
    return text


def short_name(uri: URIRef) -> str:
    """Menampilkan nama lokal URI untuk logging yang ringkas."""
    s = str(uri)
    if s.startswith(ISMO_URI):
        return f"ismo:{s[len(ISMO_URI):]}"
    return s


def map_notation_category(category: Optional[str]) -> URIRef:
    """
    Memetakan string 'Kategori Peringatan' ke subclass ismo:SpecialNotation.
    Mendukung penamaan resmi di Excel maupun variasi deskriptif.
    """
    if not category:
        return ISMO.SpecialNotation
    cat = category.strip().lower()

    if "pailit" in cat or "pkpu" in cat:
        return ISMO.BankruptcyOrPKPUNotation
    if "keuangan" in cat or "audit" in cat:
        return ISMO.FinancialDistressNotation
    if "kepatuhan" in cat or "pelaporan" in cat or "pencatatan" in cat:
        return ISMO.ComplianceReportingNotation
    if "sanksi" in cat or "hukum" in cat:
        return ISMO.RegulatorySanctionNotation
    if "suara multipel" in cat or "ekonomi baru" in cat or "struktur saham" in cat:
        return ISMO.MultiVotingOrNewEconNotation
    if "pemantauan khusus" in cat or "fca" in cat:
        return ISMO.SpecialMonitoringNotation

    logger.warning("Kategori notasi tidak dikenali '%s', fallback ke ismo:SpecialNotation", category)
    return ISMO.SpecialNotation


def map_listing_board(board_text: Optional[str]) -> Optional[URIRef]:
    """Memetakan teks papan pencatatan ke individual ListingBoard yang sesuai."""
    if not board_text:
        return None
    key = re.sub(r"\s+", " ", board_text.strip().lower())
    if key in BOARD_MAP:
        return BOARD_MAP[key]
    for pattern, board_uri in BOARD_MAP.items():
        if pattern in key:
            return board_uri
    logger.warning("Papan pencatatan tidak dikenali: '%s'", board_text)
    return None


def parse_date_to_xsd_datetime(value: object) -> Optional[Literal]:
    """
    Mengonversi tanggal (ISO 'YYYY-MM-DD', Timestamp, atau format Indonesia
    seperti '09 Des 1997') menjadi Literal xsd:dateTime ('YYYY-MM-DDT00:00:00').
    """
    if value is None or pd.isna(value):
        return None

    if isinstance(value, (pd.Timestamp, datetime)):
        iso_dt = f"{value.strftime('%Y-%m-%d')}T00:00:00"
        return Literal(iso_dt, datatype=XSD.dateTime)

    text = clean_str(value)
    if not text:
        return None

    # 1) Format ISO: YYYY-MM-DD (opsional dengan waktu)
    iso_match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if iso_match:
        y, m, d = iso_match.groups()
        dt = datetime(int(y), int(m), int(d))
        return Literal(f"{dt.strftime('%Y-%m-%d')}T00:00:00", datatype=XSD.dateTime)

    # 2) Format Indonesia/Inggris: DD Mon YYYY (misal '09 Des 1997')
    id_match = re.match(r"^(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})$", text)
    if id_match:
        day_str, month_str, year_str = id_match.groups()
        month_num = MONTH_MAP.get(month_str.lower())
        if month_num:
            dt = datetime(int(year_str), month_num, int(day_str))
            return Literal(f"{dt.strftime('%Y-%m-%d')}T00:00:00", datatype=XSD.dateTime)

    # 3) Format DD/MM/YYYY atau DD-MM-YYYY
    slash_match = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", text)
    if slash_match:
        day_str, month_str, year_str = slash_match.groups()
        dt = datetime(int(year_str), int(month_str), int(day_str))
        return Literal(f"{dt.strftime('%Y-%m-%d')}T00:00:00", datatype=XSD.dateTime)

    # 4) Fallback pandas to_datetime
    try:
        parsed = pd.to_datetime(text)
        return Literal(f"{parsed.strftime('%Y-%m-%d')}T00:00:00", datatype=XSD.dateTime)
    except Exception:
        logger.warning("Gagal mem-parsing tanggal: '%s'", text)
        return None


def _parse_numeric_decimal(num_str: str) -> Optional[Decimal]:
    """Mengubah string angka (misal '31.47' atau '1,250') menjadi Decimal."""
    cleaned = num_str.strip().replace(" ", "")
    # Jika terdapat koma dan titik, anggap koma sebagai pemisah ribuan (e.g., 1,250.50)
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        # Jika pola ribuan (,XXX), hapus koma; selain itu anggap desimal Indonesia
        if re.match(r"^\d{1,3}(,\d{3})+$", cleaned):
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_dividend_value(value: object) -> Tuple[Optional[Decimal], Optional[Decimal]]:
    """
    Mem-parsing kolom 'Nilai Dividen'.
    Mengembalikan tuple (total_cash_dividend_idr, dividend_per_share_idr):
      - 'Total Rp31.47 T'  -> (Decimal('31470000000000'), None)
      - 'Total Rp500 M'    -> (Decimal('500000000000'), None)
      - 'Rp66/saham'       -> (None, Decimal('66'))
    """
    text = clean_str(value)
    if not text:
        return None, None

    # Pola 1: Total RpX.XX T / M / Jt
    total_match = re.search(
        r"total\s*rp\.?\s*([\d.,]+)\s*([a-zA-Z]*)",
        text,
        flags=re.IGNORECASE,
    )
    if total_match:
        num = _parse_numeric_decimal(total_match.group(1))
        unit = total_match.group(2).strip().lower()
        if num is not None:
            multiplier = Decimal("1")
            if unit in {"t", "triliun", "trilyun"}:
                multiplier = Decimal("1000000000000")
            elif unit in {"m", "b", "miliar", "milyar"}:
                multiplier = Decimal("1000000000")
            elif unit in {"jt", "juta"}:
                multiplier = Decimal("1000000")
            total_val = (num * multiplier).normalize()
            # Hindari notasi saintifik pada Decimal (misal 3.147E+13 -> 31470000000000)
            total_val = Decimal(format(total_val, "f"))
            return total_val, None

    # Pola 2: RpXX/saham
    dps_match = re.search(
        r"rp\.?\s*([\d.,]+)\s*/\s*saham",
        text,
        flags=re.IGNORECASE,
    )
    if dps_match:
        num = _parse_numeric_decimal(dps_match.group(1))
        if num is not None:
            return None, num

    logger.warning("Format 'Nilai Dividen' tidak dikenali: '%s'", text)
    return None, None


# ==============================================================================
# HELPER PROTEKSI EXISTING INDIVIDUALS & FUNCTIONAL PROPERTIES
# ==============================================================================

def set_functional_property(
    g: Graph,
    subject: URIRef,
    predicate: URIRef,
    obj: Node,
    existing_individuals: Set[URIRef],
    overwrite: bool = False,
) -> bool:
    """
    Mengatur nilai owl:FunctionalProperty secara aman hanya untuk instance BARU
    (tidak ada di existing_individuals) agar tidak pernah memiliki nilai ganda.

    - Jika subject ada di existing_individuals: SKIP sepenuhnya (return False).
    - Jika subject sudah memiliki nilai pada predicate:
        * overwrite=False -> pertahankan nilai lama (return False).
        * overwrite=True  -> hapus nilai lama, pasang nilai baru (return True).
    - Jika belum ada nilai: tambahkan triple baru (return True).
    """
    if subject in existing_individuals:
        return False

    has_existing_val = any(True for _ in g.objects(subject, predicate))
    if has_existing_val:
        if not overwrite:
            return False
        g.remove((subject, predicate, None))

    g.add((subject, predicate, obj))
    return True


def add_triple_safe(
    g: Graph,
    subject: URIRef,
    predicate: URIRef,
    obj: Node,
    existing_individuals: Set[URIRef],
) -> bool:
    """Menambahkan triple hanya jika subject BUKAN merupakan instance existing."""
    if subject in existing_individuals:
        return False
    g.add((subject, predicate, obj))
    return True


def ensure_new_individual(
    g: Graph,
    uri: URIRef,
    cls: URIRef,
    existing_individuals: Set[URIRef],
) -> bool:
    """
    Memastikan URI baru memiliki rdf:type owl:NamedIndividual dan kelas spesifiknya.
    Jika URI sudah ada di existing_individuals, return False tanpa memodifikasi graph.
    """
    if uri in existing_individuals:
        return False
    g.add((uri, RDF.type, OWL.NamedIndividual))
    g.add((uri, RDF.type, cls))
    return True


def ensure_issuer_type(
    g: Graph,
    issuer_uri: URIRef,
    issuer_cls: URIRef,
    existing_individuals: Set[URIRef],
) -> bool:
    """
    Menetapkan tipe ListedIssuer / ShariaIssuer / ConventionalIssuer untuk emiten baru,
    sekaligus mencegah konflik disjoint antara ShariaIssuer dan ConventionalIssuer.
    """
    if issuer_uri in existing_individuals:
        return False

    g.add((issuer_uri, RDF.type, OWL.NamedIndividual))

    if issuer_cls == ISMO.ShariaIssuer and (issuer_uri, RDF.type, ISMO.ConventionalIssuer) in g:
        logger.warning(
            "Konflik disjoint dicegah pada %s: sudah bertipe ConventionalIssuer, tidak ditambahkan ShariaIssuer.",
            short_name(issuer_uri),
        )
        return False

    if issuer_cls == ISMO.ConventionalIssuer and (issuer_uri, RDF.type, ISMO.ShariaIssuer) in g:
        logger.warning(
            "Konflik disjoint dicegah pada %s: sudah bertipe ShariaIssuer, tidak ditambahkan ConventionalIssuer.",
            short_name(issuer_uri),
        )
        return False

    g.add((issuer_uri, RDF.type, issuer_cls))
    return True


# ==============================================================================
# PROSES POPULASI PER SHEET EXCEL
# ==============================================================================

def populate_notasi_khusus(
    g: Graph,
    df: pd.DataFrame,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
) -> None:
    """Sheet A: Notasi_Khusus -> subclass ismo:SpecialNotation."""
    logger.info("Memproses sheet 'Notasi_Khusus' (%d baris)...", len(df))

    for _, row in df.iterrows():
        code = clean_str(row.get("Kode"))
        if not code:
            continue

        notation_uri = ISMO[f"Notasi_{sanitize_uri_part(code)}"]
        if notation_uri in existing_individuals:
            skipped_existing.add(notation_uri)
            continue

        category = clean_str(row.get("Kategori Peringatan"))
        meaning = clean_str(row.get("Arti Resmi Notasi Khusus (IDX)"))
        notation_cls = map_notation_category(category)

        ensure_new_individual(g, notation_uri, notation_cls, existing_individuals)
        set_functional_property(
            g, notation_uri, ISMO.notationCode,
            Literal(code, datatype=XSD.string),
            existing_individuals,
        )
        if meaning:
            set_functional_property(
                g, notation_uri, ISMO.notationMeaning,
                Literal(meaning, datatype=XSD.string),
                existing_individuals,
            )


def populate_emiten_kunci(
    g: Graph,
    df: pd.DataFrame,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
) -> None:
    """Sheet B: Emiten_Kunci -> Issuer, IDXListedShare, IDXICSector, dan CashDividend."""
    logger.info("Memproses sheet 'Emiten_Kunci' (%d baris)...", len(df))

    for _, row in df.iterrows():
        ticker = clean_str(row.get("Ticker"))
        if not ticker:
            continue
        ticker_clean = sanitize_uri_part(ticker.upper())

        issuer_uri = ISMO[f"PT_{ticker_clean}"]
        share_uri = ISMO[f"{ticker_clean}_Share"]
        dividend_uri = ISMO[f"Dividen_{ticker_clean}"]

        issuer_name = clean_str(row.get("Nama Emiten"))
        board_text = clean_str(row.get("Papan"))
        sector_text = clean_str(row.get("Sektor IDX-IC"))
        des_status = clean_str(row.get("Status DES OJK")) or ""
        main_business = clean_str(row.get("Usaha Utama")) or ""

        is_syariah_des = "syariah" in des_status.lower() and "non-syariah" not in des_status.lower()
        is_syariah_business = "syariah" in main_business.lower()

        # --- 1) Sektor IDX-IC ---
        sector_uri: Optional[URIRef] = None
        if sector_text:
            sector_uri = ISMO[f"Sektor_{sanitize_uri_part(sector_text)}"]
            if sector_uri in existing_individuals:
                skipped_existing.add(sector_uri)
            else:
                ensure_new_individual(g, sector_uri, ISMO.IDXICSector, existing_individuals)
                label_text = (
                    sector_text
                    if sector_text.lower().startswith("sektor ")
                    else f"Sektor {sector_text}"
                )
                set_functional_property(
                    g, sector_uri, RDFS.label,
                    Literal(label_text, datatype=XSD.string),
                    existing_individuals,
                )

        # --- 2) Issuer (ismo:PT_<Ticker>) ---
        if issuer_uri in existing_individuals:
            skipped_existing.add(issuer_uri)
        else:
            issuer_cls = (
                ISMO.ShariaIssuer
                if (is_syariah_des and is_syariah_business)
                else ISMO.ConventionalIssuer
            )
            ensure_issuer_type(g, issuer_uri, issuer_cls, existing_individuals)
            if issuer_name:
                set_functional_property(
                    g, issuer_uri, ISMO.issuerName,
                    Literal(issuer_name, datatype=XSD.string),
                    existing_individuals,
                )
            if sector_uri is not None:
                set_functional_property(
                    g, issuer_uri, ISMO.belongsToSector,
                    sector_uri,
                    existing_individuals,
                )

            if (not is_syariah_des) and ("perbankan" in main_business.lower()):
                activity_uri = ISMO.Usaha_Perbankan_Konvensional
            else:
                activity_uri = ISMO.Usaha_Halal_Umum
            add_triple_safe(g, issuer_uri, ISMO.conductsBusinessActivity, activity_uri, existing_individuals)

        # --- 3) Saham (ismo:<Ticker>_Share) ---
        if share_uri in existing_individuals:
            skipped_existing.add(share_uri)
        else:
            ensure_new_individual(g, share_uri, ISMO.IDXListedShare, existing_individuals)
            set_functional_property(
                g, share_uri, ISMO.tickerSymbol,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
            )
            set_functional_property(
                g, share_uri, ISMO.displayCode,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
                overwrite=False,
            )
            set_functional_property(
                g, share_uri, ISMO.issuedBy,
                issuer_uri,
                existing_individuals,
            )
            board_uri = map_listing_board(board_text)
            if board_uri is not None:
                set_functional_property(
                    g, share_uri, ISMO.listedOnBoard,
                    board_uri,
                    existing_individuals,
                )
            if is_syariah_des:
                add_triple_safe(
                    g, share_uri, ISMO.listedInDES,
                    ISMO.DES_Periodik_2025_II,
                    existing_individuals,
                )

        # --- 4) Dividen (ismo:Dividen_<Ticker>) ---
        # Hanya buat jika Dividen_<Ticker> DAN <Ticker>_Share keduanya belum ada di existing_individuals
        if dividend_uri in existing_individuals:
            skipped_existing.add(dividend_uri)
            continue
        if share_uri in existing_individuals:
            # Cegah penambahan dividen ganda untuk saham existing (misal BBCA_Share -> Dividen_Interim_BBCA)
            continue

        cum_dt = parse_date_to_xsd_datetime(row.get("Cum Date"))
        ex_dt = parse_date_to_xsd_datetime(row.get("Ex Date"))
        rec_dt = parse_date_to_xsd_datetime(row.get("Recording Date"))
        pay_dt = parse_date_to_xsd_datetime(row.get("Payment Date"))
        total_div, dps_div = parse_dividend_value(row.get("Nilai Dividen"))

        if any(x is not None for x in (cum_dt, ex_dt, rec_dt, pay_dt, total_div, dps_div)):
            ensure_new_individual(g, dividend_uri, ISMO.CashDividend, existing_individuals)
            add_triple_safe(g, share_uri, ISMO.hasCorporateAction, dividend_uri, existing_individuals)
            add_triple_safe(
                g, dividend_uri, ISMO.triggersPriceEffect,
                ISMO.Efek_Penyesuaian_ExDividend,
                existing_individuals,
            )
            if cum_dt is not None:
                set_functional_property(g, dividend_uri, ISMO.cumDate, cum_dt, existing_individuals)
            if ex_dt is not None:
                set_functional_property(g, dividend_uri, ISMO.exDate, ex_dt, existing_individuals)
            if rec_dt is not None:
                set_functional_property(g, dividend_uri, ISMO.recordingDate, rec_dt, existing_individuals)
            if pay_dt is not None:
                set_functional_property(g, dividend_uri, ISMO.paymentDate, pay_dt, existing_individuals)
            if total_div is not None:
                set_functional_property(
                    g, dividend_uri, ISMO.totalCashDividendIDR,
                    Literal(total_div, datatype=XSD.decimal),
                    existing_individuals,
                )
            if dps_div is not None:
                set_functional_property(
                    g, dividend_uri, ISMO.dividendPerShareIDR,
                    Literal(dps_div, datatype=XSD.decimal),
                    existing_individuals,
                )


def populate_emiten_notasi(
    g: Graph,
    df: pd.DataFrame,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
) -> None:
    """Sheet C: Emiten_Notasi -> Saham dengan Notasi Khusus & status FCA/DES."""
    logger.info("Memproses sheet 'Emiten_Notasi' (%d baris)...", len(df))

    for _, row in df.iterrows():
        ticker = clean_str(row.get("Ticker"))
        if not ticker:
            continue
        ticker_clean = sanitize_uri_part(ticker.upper())

        issuer_uri = ISMO[f"PT_{ticker_clean}"]
        share_uri = ISMO[f"{ticker_clean}_Share"]

        display_code = clean_str(row.get("Kode Tampil")) or ticker.upper()
        issuer_name = clean_str(row.get("Nama Emiten"))
        notasi_raw = clean_str(row.get("Notasi")) or ""
        fca_status = (clean_str(row.get("Pemantauan Khusus (X)")) or "").lower()
        des_flag = (clean_str(row.get("Masuk DES OJK")) or "").lower()

        # --- Issuer ---
        if issuer_uri in existing_individuals:
            skipped_existing.add(issuer_uri)
        else:
            ensure_issuer_type(g, issuer_uri, ISMO.ListedIssuer, existing_individuals)
            if issuer_name:
                set_functional_property(
                    g, issuer_uri, ISMO.issuerName,
                    Literal(issuer_name, datatype=XSD.string),
                    existing_individuals,
                )

        # --- Saham ---
        if share_uri in existing_individuals:
            skipped_existing.add(share_uri)
        else:
            ensure_new_individual(g, share_uri, ISMO.IDXListedShare, existing_individuals)
            set_functional_property(
                g, share_uri, ISMO.tickerSymbol,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
            )
            # Prioritaskan displayCode dari Kode Tampil (misal SCNP.F)
            set_functional_property(
                g, share_uri, ISMO.displayCode,
                Literal(display_code, datatype=XSD.string),
                existing_individuals,
                overwrite=True,
            )
            set_functional_property(
                g, share_uri, ISMO.issuedBy,
                issuer_uri,
                existing_individuals,
            )

            # Pisahkan Notasi berdasarkan koma (misal 'E, L, Y, X')
            for code in [c.strip().upper() for c in notasi_raw.split(",") if c.strip()]:
                notation_uri = ISMO[f"Notasi_{sanitize_uri_part(code)}"]
                add_triple_safe(
                    g, share_uri, ISMO.hasSpecialNotation,
                    notation_uri,
                    existing_individuals,
                )

            if fca_status == "ya (fca)" or ("ya" in fca_status and "fca" in fca_status):
                set_functional_property(
                    g, share_uri, ISMO.listedOnBoard,
                    ISMO.Papan_Pemantauan_Khusus,
                    existing_individuals,
                    overwrite=True,
                )

            if des_flag == "ya":
                add_triple_safe(
                    g, share_uri, ISMO.listedInDES,
                    ISMO.DES_Periodik_2025_II,
                    existing_individuals,
                )


def populate_sampel_papan(
    g: Graph,
    df: pd.DataFrame,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
) -> None:
    """Sheet D: Sampel_Papan -> Tanggal Pencatatan (listingDate) & Papan Pencatatan."""
    logger.info("Memproses sheet 'Sampel_Papan' (%d baris)...", len(df))

    for _, row in df.iterrows():
        ticker = clean_str(row.get("Ticker"))
        if not ticker:
            continue
        ticker_clean = sanitize_uri_part(ticker.upper())

        issuer_uri = ISMO[f"PT_{ticker_clean}"]
        share_uri = ISMO[f"{ticker_clean}_Share"]

        issuer_name = clean_str(row.get("Nama Emiten"))
        listing_dt = parse_date_to_xsd_datetime(row.get("Tanggal Pencatatan"))
        board_uri = map_listing_board(clean_str(row.get("Papan Pencatatan (IDX)")))
        des_flag = (clean_str(row.get("Masuk DES OJK")) or "").lower()

        # --- Issuer ---
        if issuer_uri in existing_individuals:
            skipped_existing.add(issuer_uri)
        else:
            ensure_issuer_type(g, issuer_uri, ISMO.ListedIssuer, existing_individuals)
            if issuer_name:
                set_functional_property(
                    g, issuer_uri, ISMO.issuerName,
                    Literal(issuer_name, datatype=XSD.string),
                    existing_individuals,
                )

        # --- Saham ---
        if share_uri in existing_individuals:
            skipped_existing.add(share_uri)
        else:
            ensure_new_individual(g, share_uri, ISMO.IDXListedShare, existing_individuals)
            set_functional_property(
                g, share_uri, ISMO.tickerSymbol,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
            )
            set_functional_property(
                g, share_uri, ISMO.displayCode,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
                overwrite=False,
            )
            set_functional_property(
                g, share_uri, ISMO.issuedBy,
                issuer_uri,
                existing_individuals,
            )
            if listing_dt is not None:
                set_functional_property(
                    g, share_uri, ISMO.listingDate,
                    listing_dt,
                    existing_individuals,
                )
            if board_uri is not None:
                set_functional_property(
                    g, share_uri, ISMO.listedOnBoard,
                    board_uri,
                    existing_individuals,
                )
            if des_flag == "ya":
                add_triple_safe(
                    g, share_uri, ISMO.listedInDES,
                    ISMO.DES_Periodik_2025_II,
                    existing_individuals,
                )


def populate_des_ojk(
    g: Graph,
    df: pd.DataFrame,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
) -> None:
    """Sheet E: DES_OJK_656_Saham -> 656 saham DES OJK (Kategori I & Kategori II)."""
    logger.info("Memproses sheet 'DES_OJK_656_Saham' (%d baris)...", len(df))

    for _, row in df.iterrows():
        ticker = clean_str(row.get("Kode Saham"))
        if not ticker:
            continue
        ticker_clean = sanitize_uri_part(ticker.upper())

        issuer_uri = ISMO[f"PT_{ticker_clean}"]
        share_uri = ISMO[f"{ticker_clean}_Share"]

        kategori = (clean_str(row.get("Kategori DES OJK")) or "").lower()
        ref_source = clean_str(row.get("Referensi Sumber")) or ""

        # --- Saham ---
        if share_uri in existing_individuals:
            skipped_existing.add(share_uri)
        else:
            ensure_new_individual(g, share_uri, ISMO.IDXListedShare, existing_individuals)
            set_functional_property(
                g, share_uri, ISMO.tickerSymbol,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
            )
            # Hanya isi displayCode jika belum memiliki displayCode (misal kode ber-notasi SCNP.F)
            set_functional_property(
                g, share_uri, ISMO.displayCode,
                Literal(ticker.upper(), datatype=XSD.string),
                existing_individuals,
                overwrite=False,
            )
            add_triple_safe(
                g, share_uri, ISMO.listedInDES,
                ISMO.DES_Periodik_2025_II,
                existing_individuals,
            )
            set_functional_property(
                g, share_uri, ISMO.issuedBy,
                issuer_uri,
                existing_individuals,
            )

        # --- Issuer ---
        if issuer_uri in existing_individuals:
            skipped_existing.add(issuer_uri)
        else:
            # Cek Kategori II lebih dulu agar tidak tertukar substring 'kategori i'
            is_kat_ii = "kategori ii" in kategori or "screened sharia" in kategori
            is_kat_i = (not is_kat_ii) and (
                bool(re.search(r"kategori\s+i(?!i)\b", kategori))
                or "sharia issuer" in kategori
                or "emiten syariah" in kategori
            )

            if is_kat_i:
                ensure_issuer_type(g, issuer_uri, ISMO.ShariaIssuer, existing_individuals)
                # Ekstrak nama emiten dari Referensi Sumber Kategori I jika berpola '<no> <TICKER> <Nama>'
                name_match = re.match(
                    rf"^\d+\s+{re.escape(ticker.upper())}\s+(.+)$",
                    ref_source,
                    flags=re.IGNORECASE,
                )
                if name_match:
                    set_functional_property(
                        g, issuer_uri, ISMO.issuerName,
                        Literal(name_match.group(1).strip(), datatype=XSD.string),
                        existing_individuals,
                        overwrite=False,
                    )
            elif is_kat_ii:
                ensure_issuer_type(g, issuer_uri, ISMO.ConventionalIssuer, existing_individuals)
                add_triple_safe(
                    g, issuer_uri, ISMO.conductsBusinessActivity,
                    ISMO.Usaha_Halal_Umum,
                    existing_individuals,
                )
            else:
                ensure_issuer_type(g, issuer_uri, ISMO.ListedIssuer, existing_individuals)


# ==============================================================================
# VALIDASI INTEGRITAS & LOGGING RINGKASAN
# ==============================================================================

def get_subclasses_transitive(g: Graph, root_cls: URIRef) -> Set[URIRef]:
    """Mengembalikan root_cls beserta seluruh subclass-nya secara transitif via rdfs:subClassOf."""
    result = {root_cls}
    frontier = [root_cls]
    while frontier:
        current = frontier.pop()
        for sub in g.subjects(RDFS.subClassOf, current):
            if isinstance(sub, URIRef) and sub not in result:
                result.add(sub)
                frontier.append(sub)
    return result


def count_new_individuals_by_class(
    g: Graph,
    existing_individuals: Set[URIRef],
    target_classes: Iterable[Tuple[str, URIRef]],
) -> Dict[str, int]:
    """Menghitung jumlah individual BARU per kelas utama (termasuk subclass-nya)."""
    all_new_individuals = set(g.subjects(RDF.type, OWL.NamedIndividual)) - existing_individuals
    counts: Dict[str, int] = {}

    for label, cls_uri in target_classes:
        valid_classes = get_subclasses_transitive(g, cls_uri)
        matched = {
            ind
            for ind in all_new_individuals
            if any((ind, RDF.type, c) in g for c in valid_classes)
        }
        counts[label] = len(matched)

    return counts


def validate_graph_integrity(
    g: Graph,
    existing_individuals: Set[URIRef],
    existing_snapshot: Set[Tuple[Node, Node, Node]],
) -> None:
    """
    Memvalidasi bahwa:
      1. Tidak ada satu pun triple milik existing_individuals yang berubah/bertambah/terhapus.
      2. Tidak ada owl:FunctionalProperty yang memiliki lebih dari 1 nilai pada subject yang sama.
      3. Tidak ada individual yang bertipe ganda ShariaIssuer & ConventionalIssuer.
    """
    # 1) Proteksi Read-Only Existing Individuals
    current_existing_triples = {
        (s, p, o)
        for s in existing_individuals
        for p, o in g.predicate_objects(s)
    }
    if current_existing_triples != existing_snapshot:
        added = current_existing_triples - existing_snapshot
        removed = existing_snapshot - current_existing_triples
        raise AssertionError(
            f"Pelanggaran proteksi existing_individuals! Ditambah={len(added)}, Dihapus={len(removed)}"
        )

    # 2) Validasi keunikan seluruh owl:FunctionalProperty
    functional_props = set(g.subjects(RDF.type, OWL.FunctionalProperty))
    violations = []
    for prop in functional_props:
        subj_vals: Dict[Node, Set[Node]] = {}
        for s, o in g.subject_objects(prop):
            subj_vals.setdefault(s, set()).add(o)
        for s, vals in subj_vals.items():
            if len(vals) > 1:
                violations.append((s, prop, vals))

    if violations:
        sample = violations[:5]
        raise AssertionError(
            f"Ditemukan {len(violations)} pelanggaran owl:FunctionalProperty! Sampel: {sample}"
        )

    # 3) Validasi disjoint ShariaIssuer vs ConventionalIssuer
    sharia_issuers = set(g.subjects(RDF.type, ISMO.ShariaIssuer))
    conv_issuers = set(g.subjects(RDF.type, ISMO.ConventionalIssuer))
    overlap = sharia_issuers & conv_issuers
    if overlap:
        raise AssertionError(
            f"Konflik disjoint ShariaIssuer vs ConventionalIssuer ditemukan: {overlap}"
        )


def log_summary(
    triples_before: int,
    triples_after: int,
    existing_individuals: Set[URIRef],
    skipped_existing: Set[URIRef],
    new_counts_by_class: Dict[str, int],
    total_new_individuals: int,
    output_path: Path,
) -> None:
    """Mencetak ringkasan eksekusi populasi ontologi."""
    sep = "=" * 72
    logger.info(sep)
    logger.info("RINGKASAN POPULASI ONTOLOGI ISMO")
    logger.info(sep)
    logger.info("File output               : %s", output_path)
    logger.info("Jumlah triple sebelum     : %d", triples_before)
    logger.info("Jumlah triple sesudah     : %d (+%d triple baru)", triples_after, triples_after - triples_before)
    logger.info("Total existing individuals: %d (100%% read-only terjaga)", len(existing_individuals))
    logger.info("Existing di-skip dari XLS : %d individual", len(skipped_existing))

    sample_skipped = sorted(short_name(u) for u in skipped_existing)[:15]
    if sample_skipped:
        more = len(skipped_existing) - len(sample_skipped)
        suffix = f" ... (+{more} lainnya)" if more > 0 else ""
        logger.info("  Sampel di-skip          : %s%s", ", ".join(sample_skipped), suffix)

    logger.info("Total individual BARU     : %d", total_new_individuals)
    logger.info("Rincian individual baru per kelas utama:")
    for cls_name, count in new_counts_by_class.items():
        logger.info("  - %-22s: %d", cls_name, count)
    logger.info(sep)


# ==============================================================================
# PIPELINE UTAMA
# ==============================================================================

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


def run_population(input_ttl: Path, excel_path: Path, output_ttl: Path) -> None:
    """Menjalankan seluruh pipeline load -> snapshot -> populate -> validate -> save."""
    if not input_ttl.exists():
        raise FileNotFoundError(f"File ontologi tidak ditemukan: {input_ttl}")
    if not excel_path.exists():
        raise FileNotFoundError(f"File Excel tidak ditemukan: {excel_path}")

    # 1. Load ontologi existing (format Turtle)
    logger.info("Memuat ontologi existing: %s", input_ttl)
    g = Graph()
    g.parse(str(input_ttl), format="turtle")
    # Pastikan prefix ismo selalu terikat
    g.bind("ismo", ISMO, override=True)

    triples_before = len(g)

    # 2. Ambil seluruh URI existing NamedIndividual (Read-Only Guard)
    existing_individuals: Set[URIRef] = set(g.subjects(RDF.type, OWL.NamedIndividual))
    existing_snapshot: Set[Tuple[Node, Node, Node]] = {
        (s, p, o)
        for s in existing_individuals
        for p, o in g.predicate_objects(s)
    }
    logger.info(
        "Ontologi dimuat: %d triple, %d existing NamedIndividuals dilindungi.",
        triples_before,
        len(existing_individuals),
    )

    skipped_existing: Set[URIRef] = set()

    # 3. Baca seluruh sheet Excel yang diperlukan
    logger.info("Membaca workbook Excel: %s", excel_path)
    sheets = pd.read_excel(
        excel_path,
        sheet_name=[
            "Notasi_Khusus",
            "Emiten_Kunci",
            "Emiten_Notasi",
            "Sampel_Papan",
            "DES_OJK_656_Saham",
        ],
        engine="openpyxl",
    )

    # 4. Jalankan pemetaan per sheet secara berurutan
    populate_notasi_khusus(g, sheets["Notasi_Khusus"], existing_individuals, skipped_existing)
    populate_emiten_kunci(g, sheets["Emiten_Kunci"], existing_individuals, skipped_existing)
    populate_emiten_notasi(g, sheets["Emiten_Notasi"], existing_individuals, skipped_existing)
    populate_sampel_papan(g, sheets["Sampel_Papan"], existing_individuals, skipped_existing)
    populate_des_ojk(g, sheets["DES_OJK_656_Saham"], existing_individuals, skipped_existing)

    # 5. Validasi integritas ontologi sebelum menyimpan
    validate_graph_integrity(g, existing_individuals, existing_snapshot)
    logger.info("Validasi integritas lolos: 0 modifikasi existing, 0 pelanggaran FunctionalProperty, 0 konflik disjoint.")

    # 6. Simpan hasil ke file baru (format Turtle)
    output_ttl.parent.mkdir(parents=True, exist_ok=True)
    g.serialize(destination=str(output_ttl), format="turtle")

    # 7. Hitung statistik & cetak ringkasan
    triples_after = len(g)
    total_new_individuals = len(set(g.subjects(RDF.type, OWL.NamedIndividual)) - existing_individuals)
    main_classes = [
        ("IDXListedShare", ISMO.IDXListedShare),
        ("ListedIssuer", ISMO.ListedIssuer),
        ("DividendAction", ISMO.DividendAction),
        ("SpecialNotation", ISMO.SpecialNotation),
        ("IDXICSector", ISMO.IDXICSector),
    ]
    new_counts = count_new_individuals_by_class(g, existing_individuals, main_classes)

    log_summary(
        triples_before=triples_before,
        triples_after=triples_after,
        existing_individuals=existing_individuals,
        skipped_existing=skipped_existing,
        new_counts_by_class=new_counts,
        total_new_individuals=total_new_individuals,
        output_path=output_ttl,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Populasi ontologi ISMO (ismo.ttl) dari Excel ISMO_Daftar_Istilah_Lengkap.xlsx."
    )
    parser.add_argument(
        "--input",
        default=None,
        help=f"Path ke file ontologi input ismo.ttl (default: {DEFAULT_INPUT_TTL})",
    )
    parser.add_argument(
        "--excel",
        default=None,
        help=f"Path ke file Excel dataset (default: {DEFAULT_EXCEL_PATH})",
    )
    parser.add_argument(
        "--output",
        default=None,
        help=f"Path ke file ontologi output ismo_populated.ttl (default: {DEFAULT_OUTPUT_TTL})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_ttl = resolve_path(args.input, DEFAULT_INPUT_TTL, "ismo.ttl")
    excel_path = resolve_path(args.excel, DEFAULT_EXCEL_PATH, "ISMO_Daftar_Istilah_Lengkap.xlsx")
    output_ttl = Path(args.output).resolve() if args.output else DEFAULT_OUTPUT_TTL

    run_population(input_ttl=input_ttl, excel_path=excel_path, output_ttl=output_ttl)


if __name__ == "__main__":
    main()
