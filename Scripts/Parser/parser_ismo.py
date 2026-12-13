#!/usr/bin/env python3
"""
ISMO Master Dataset Parser
==========================
Menggabungkan seluruh hasil scraping BEI (IDX) dan parsing DES OJK
menjadi satu file JSON utuh yang siap dipetakan ke ontologi ISMO (.ttl).

Input (folder data/):
  - ismo_market_normalized.json  (944 saham, papan, referencePrice)
  - idx_emiten_detail_apis.json  (profil lengkap, sektor IDX-IC, dividen)
  - idx_emiten_profiles.json     (fallback profil DOM)
  - idx_dom_raw.json             (notasi khusus & tabel pasar terbaru)
  - ojk_des_parsed.json          (656 saham DES OJK Kategori I & II)
  - idx_concepts_raw.json        (definisi sektor IDX-IC & kriteria POJK 8/2025)
  - ismo_clean_dataset.json      (referensi 18 katalog notasi & sampel flagged)

Output:
  - data/ismo_master_dataset.json
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path("data")
OUTPUT_PATH = DATA_DIR / "ismo_master_dataset.json"

# ==============================================================================
# KONSTANTA PEMETAAN ONTOLOGI ISMO
# ==============================================================================

BOARD_MAP = {
    "utama": "Papan_Utama",
    "main": "Papan_Utama",
    "pengembangan": "Papan_Pengembangan",
    "development": "Papan_Pengembangan",
    "akselerasi": "Papan_Akselerasi",
    "acceleration": "Papan_Akselerasi",
    "ekonomi baru": "Papan_Ekonomi_Baru",
    "new economy": "Papan_Ekonomi_Baru",
    "pemantauan khusus": "Papan_Pemantauan_Khusus",
    "watchlist": "Papan_Pemantauan_Khusus",
}

NOTATION_CATEGORY_MAP = {
    "A": "FinancialDistressNotation",
    "D": "FinancialDistressNotation",
    "E": "FinancialDistressNotation",
    "S": "FinancialDistressNotation",
    "B": "BankruptcyOrPKPUNotation",
    "M": "BankruptcyOrPKPUNotation",
    "C": "RegulatorySanctionNotation",
    "F": "RegulatorySanctionNotation",
    "G": "RegulatorySanctionNotation",
    "Q": "RegulatorySanctionNotation",
    "V": "RegulatorySanctionNotation",
    "I": "MultiVotingOrNewEconNotation",
    "K": "MultiVotingOrNewEconNotation",
    "N": "MultiVotingOrNewEconNotation",
    "L": "ComplianceReportingNotation",
    "P": "ComplianceReportingNotation",
    "Y": "ComplianceReportingNotation",
    "X": "SpecialMonitoringNotation",
}

LISTING_BOARDS_META = [
    {
        "uri": "ismo:Papan_Utama",
        "rdf_type": "ismo:MainBoard",
        "label": "Papan Utama",
        "operated_by": "ismo:BEI_IDX",
        "uses_trading_mechanism": "ismo:Mekanisme_Continuous_Auction",
        "governed_by_auto_rejection": "ismo:Aturan_ARA_ARB_Reguler",
    },
    {
        "uri": "ismo:Papan_Pengembangan",
        "rdf_type": "ismo:DevelopmentBoard",
        "label": "Papan Pengembangan",
        "operated_by": "ismo:BEI_IDX",
        "uses_trading_mechanism": "ismo:Mekanisme_Continuous_Auction",
        "governed_by_auto_rejection": "ismo:Aturan_ARA_ARB_Reguler",
    },
    {
        "uri": "ismo:Papan_Akselerasi",
        "rdf_type": "ismo:AccelerationBoard",
        "label": "Papan Akselerasi",
        "operated_by": "ismo:BEI_IDX",
        "uses_trading_mechanism": "ismo:Mekanisme_Continuous_Auction",
        "governed_by_auto_rejection": "ismo:Aturan_ARA_ARB_Reguler",
    },
    {
        "uri": "ismo:Papan_Ekonomi_Baru",
        "rdf_type": "ismo:NewEconomyBoard",
        "label": "Papan Ekonomi Baru",
        "operated_by": "ismo:BEI_IDX",
        "uses_trading_mechanism": "ismo:Mekanisme_Continuous_Auction",
        "governed_by_auto_rejection": "ismo:Aturan_ARA_ARB_Reguler",
    },
    {
        "uri": "ismo:Papan_Pemantauan_Khusus",
        "rdf_type": "ismo:WatchlistBoard",
        "label": "Papan Pemantauan Khusus",
        "operated_by": "ismo:BEI_IDX",
        "uses_trading_mechanism": "ismo:Mekanisme_Full_Call_Auction",
        "governed_by_auto_rejection": "ismo:Aturan_ARA_ARB_FCA",
    },
]

# Konstituen indeks acuan utama (bisa ditambah jika sudah punya hasil scrape indeks penuh)
KNOWN_INDEX_CONSTITUENTS = {
    "Indeks_JII": {"ASII", "BRIS", "ICBP", "TLKM"},
    "Indeks_LQ45": {"BBCA", "BBRI", "BMRI", "TLKM", "ASII", "ICBP", "BRIS"},
    "Indeks_IHSG": {"BBCA", "BBRI", "BMRI", "TLKM", "ASII", "ICBP", "BRIS"},
}


# ==============================================================================
# HELPER UTILITIES
# ==============================================================================

def load_json_safe(path: Path) -> Any:
    if not path.exists():
        print(f"[SKIP] File tidak ditemukan: {path}")
        return None
    with open(path, "r", encoding="utf-8") as f:
        print(f"[LOAD] {path}")
        return json.load(f)


def normalize_board(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    txt = str(raw).replace("ismo:", "").replace("_", " ").strip().lower()
    for key, board_name in BOARD_MAP.items():
        if key in txt:
            return f"ismo:{board_name}"
    return None


def normalize_sector_uri(raw_sector: Optional[str]) -> Optional[str]:
    if not raw_sector:
        return None
    cleaned = re.sub(r"\([A-Z]\)", "", str(raw_sector))
    cleaned = re.sub(r"[^A-Za-z0-9\s]", " ", cleaned).strip()
    if not cleaned:
        return None
    words = [w.capitalize() for w in cleaned.split()]
    if words[0].lower() != "sektor":
        words.insert(0, "Sektor")
    return "ismo:" + "_".join(words)


def normalize_date_iso(raw_date: Optional[str]) -> Optional[str]:
    if not raw_date:
        return None
    txt = str(raw_date).strip()
    # Abaikan tanggal placeholder sistem lama (1900 / 1911 / 1970)
    if txt.startswith(("1900-01-01", "1911-01-01", "1970-01-01")):
        return None
    if re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", txt):
        return txt[:10] + "T00:00:00"
    if re.match(r"^\d{4}-\d{2}-\d{2}$", txt):
        return f"{txt}T00:00:00"

    months = {
        "jan": "01", "januari": "01", "january": "01",
        "feb": "02", "februari": "02", "february": "02",
        "mar": "03", "maret": "03", "march": "03",
        "apr": "04", "april": "04",
        "mei": "05", "may": "05",
        "jun": "06", "juni": "06", "june": "06",
        "jul": "07", "juli": "07", "july": "07",
        "agu": "08", "agustus": "08", "aug": "08", "august": "08",
        "sep": "09", "september": "09",
        "okt": "10", "oktober": "10", "oct": "10", "october": "10",
        "nov": "11", "november": "11",
        "des": "12", "desember": "12", "dec": "12", "december": "12",
    }
    m = re.match(r"^(\d{1,2})[\s\-/]+([A-Za-z]+)[\s\-/]+(\d{4})$", txt)
    if m:
        day = m.group(1).zfill(2)
        mon = months.get(m.group(2).lower())
        year = m.group(3)
        if mon and year not in ("1900", "1911", "1970"):
            return f"{year}-{mon}-{day}T00:00:00"
    return None


def clean_positive_number(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if num > 0 else None
    except (ValueError, TypeError):
        return None


def clean_issuer_name(name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    return re.sub(r"\s+", " ", str(name)).strip()


def pick_better_name(current: Optional[str], candidate: Optional[str], prefer_candidate: bool = False) -> Optional[str]:
    cand = clean_issuer_name(candidate)
    curr = clean_issuer_name(current)
    if not cand:
        return curr
    if not curr:
        return cand
    # Nama dari GetStockSummary sering terpotong di 30 karakter; pilih yang lebih lengkap
    if prefer_candidate or len(cand) > len(curr):
        return cand
    return curr


# ==============================================================================
# PARSER MASING-MASING SUMBER
# ==============================================================================

def parse_special_notations_catalog(
    clean_ds: Optional[Dict],
    dom_raw: Optional[Dict],
) -> List[Dict[str, str]]:
    catalog: Dict[str, Dict[str, str]] = {}

    # 1. Basis lengkap 18 notasi dari ismo_clean_dataset.json
    if clean_ds:
        for item in clean_ds.get("special_notations_catalog", []):
            code = str(item.get("code", "")).strip().upper()
            meaning = str(item.get("meaning", "")).strip()
            if code in NOTATION_CATEGORY_MAP and meaning:
                catalog[code] = {
                    "uri": f"ismo:Notasi_{code}",
                    "rdf_type": f"ismo:{NOTATION_CATEGORY_MAP[code]}",
                    "notation_code": code,
                    "notation_meaning": meaning,
                }

    # 2. Perbarui dengan definisi terbaru dari idx_dom_raw.json (baris 2 kolom)
    if dom_raw:
        for row in dom_raw.get("notasi_khusus", {}).get("table_rows", []):
            if len(row) == 2:
                code = str(row[0]).strip().upper()
                meaning = str(row[1]).strip()
                if code in NOTATION_CATEGORY_MAP and len(meaning) >= 8:
                    catalog[code] = {
                        "uri": f"ismo:Notasi_{code}",
                        "rdf_type": f"ismo:{NOTATION_CATEGORY_MAP[code]}",
                        "notation_code": code,
                        "notation_meaning": meaning,
                    }

    return [catalog[k] for k in sorted(catalog.keys())]


def parse_idx_ic_sectors(concepts_raw: Optional[Dict], emiten_apis: Optional[Dict]) -> List[Dict[str, Any]]:
    sectors: Dict[str, Dict[str, Any]] = {}

    # 1. Ekstrak daftar & deskripsi sektor IDX-IC dari idx_concepts_raw.json
    if concepts_raw:
        snippets = concepts_raw.get("produk_saham", {}).get("snippets", [])
        for s in snippets:
            txt = s.strip()
            # Pola: "Barang Baku (B)" atau "Barang Baku (B)\n\nIndustri Barang Baku mencakup..."
            m = re.match(r"^([A-Za-z&\-\s]+?)\s*\(([A-Z])\)(?:\s+(.*))?$", txt, flags=re.S)
            if m:
                label = re.sub(r"\s+", " ", m.group(1)).strip()
                code = m.group(2).strip()
                desc = re.sub(r"\s+", " ", (m.group(3) or "")).strip() or None
                uri = normalize_sector_uri(label)
                if uri:
                    if uri not in sectors:
                        sectors[uri] = {
                            "uri": uri,
                            "rdf_type": "ismo:IDXICSector",
                            "code": code,
                            "label": f"Sektor {label}",
                            "description": desc,
                        }
                    elif desc and not sectors[uri]["description"]:
                        sectors[uri]["description"] = desc

    # 2. Tambahkan sektor yang muncul di API profil emiten (mis. Energi)
    if emiten_apis:
        for entries in emiten_apis.values():
            for e in entries:
                for prof in (e.get("data", {}).get("Profiles") or []):
                    raw_sec = (prof.get("Sektor") or "").strip()
                    uri = normalize_sector_uri(raw_sec)
                    if uri and uri not in sectors:
                        sectors[uri] = {
                            "uri": uri,
                            "rdf_type": "ismo:IDXICSector",
                            "code": None,
                            "label": f"Sektor {raw_sec}",
                            "description": None,
                        }

    return sorted(sectors.values(), key=lambda x: x["uri"])


def parse_sharia_rules(concepts_raw: Optional[Dict], clean_ds: Optional[Dict]) -> Dict[str, Any]:
    rules = {
        "uri": "ismo:POJK_No_8_Tahun_2025",
        "rdf_type": "ismo:ShariaScreeningRule",
        "regulation_ref": "POJK No. 8 Tahun 2025",
        "des_periodic_schedule": "Mei dan November setiap tahun",
        "max_debt_ratio_threshold": 0.45,
        "max_non_halal_ratio_threshold": 0.05,
        "future_debt_ratio_target_10y": 0.33,
        "prohibited_activities": [],
    }

    if clean_ds and "sharia_screening_rules_ojk" in clean_ds:
        src = clean_ds["sharia_screening_rules_ojk"]
        rules["prohibited_activities"] = src.get("prohibited_activities", [])

    # Jika belum ada, ekstrak langsung dari idx_concepts_raw.json -> idx_syariah
    if not rules["prohibited_activities"] and concepts_raw:
        snips = concepts_raw.get("idx_syariah", {}).get("snippets", [])
        collecting = False
        items = []
        for s in snips:
            if "tidak melakukan kegiatan usaha" in s.lower():
                collecting = True
                continue
            if "memenuhi rasio-rasio keuangan" in s.lower():
                collecting = False
                break
            if collecting:
                items.append(s.strip())
        rules["prohibited_activities"] = items

    return rules


def parse_emiten_dividends(ticker: str, raw_dividends: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Memetakan payload 'Dividen' asli dari GetCompanyProfilesDetail ke skema ISMO."""
    parsed: List[Dict[str, Any]] = []
    for idx, d in enumerate(raw_dividends, start=1):
        jenis_raw = str(d.get("Jenis") or "").strip().lower()
        is_interim = jenis_raw in ("dti", "dividen tunai interim") or "interim" in jenis_raw
        rdf_type = "ismo:InterimCashDividend" if is_interim else "ismo:CashDividend"
        suffix = f"_{idx}" if len(raw_dividends) > 1 else ""
        uri = f"ismo:Dividen_{'Interim_' if is_interim else ''}{ticker}{suffix}"

        cum_date = normalize_date_iso(d.get("TanggalCum"))
        ex_date = normalize_date_iso(d.get("TanggalExRegulerDanNegosiasi") or d.get("TanggalEx"))
        rec_date = normalize_date_iso(d.get("TanggalDPS"))
        pay_date = normalize_date_iso(d.get("TanggalPembayaran"))
        dps = clean_positive_number(d.get("CashDividenPerSaham"))
        total_div = clean_positive_number(d.get("CashDividenTotal"))

        if not (cum_date or ex_date or pay_date):
            continue

        parsed.append({
            "uri": uri,
            "ticker": ticker,
            "share_uri": f"ismo:{ticker}_Share",
            "rdf_type": rdf_type,
            "type_code": d.get("Jenis"),
            "fiscal_year": str(d.get("TahunBuku") or "").strip() or None,
            "cum_date": cum_date,
            "ex_date": ex_date,
            "recording_date": rec_date,
            "payment_date": pay_date,
            "dividend_per_share_idr": dps,
            "total_cash_dividend_idr": total_div,
            "triggers_price_effect": "ismo:Efek_Penyesuaian_ExDividend",
        })
    return parsed


def classify_issuer_and_activity(
    ticker: str,
    issuer_name: Optional[str],
    main_business: Optional[str],
    subsector: Optional[str],
    in_ojk_des: bool,
    is_cat1_sharia_issuer: bool,
) -> Dict[str, str]:
    """Menentukan tipe emiten & aktivitas usaha secara konsisten dengan aksioma OWL ISMO."""
    if is_cat1_sharia_issuer:
        return {
            "issuer_rdf_type": "ismo:ShariaIssuer",
            "business_activity_uri": "ismo:Usaha_Halal_Umum",
        }

    text = f"{issuer_name or ''} {main_business or ''} {subsector or ''}".lower()
    is_bank = "bank" in text or "perbankan" in text
    is_sharia_name = "syariah" in text or "sharia" in text

    # Jangan pernah tandai emiten DES OJK dengan aktivitas terlarang agar tidak konflik disjoint OWL
    if not in_ojk_des and is_bank and not is_sharia_name:
        return {
            "issuer_rdf_type": "ismo:ConventionalIssuer",
            "business_activity_uri": "ismo:Usaha_Perbankan_Konvensional",
        }

    return {
        "issuer_rdf_type": "ismo:ConventionalIssuer",
        "business_activity_uri": "ismo:Usaha_Halal_Umum",
    }


# ==============================================================================
# PIPELINE PENGGABUNGAN UTAMA
# ==============================================================================

def build_master_dataset() -> Dict[str, Any]:
    market_norm = load_json_safe(DATA_DIR / "ismo_market_normalized.json")
    emiten_apis = load_json_safe(DATA_DIR / "idx_emiten_detail_apis.json")
    emiten_dom = load_json_safe(DATA_DIR / "idx_emiten_profiles.json")
    dom_raw = load_json_safe(DATA_DIR / "idx_dom_raw.json")
    ojk_des = load_json_safe(DATA_DIR / "ojk_des_parsed.json")
    concepts_raw = load_json_safe(DATA_DIR / "idx_concepts_raw.json")
    clean_ds = load_json_safe(DATA_DIR / "ismo_clean_dataset.json")

    stocks: Dict[str, Dict[str, Any]] = {}
    all_dividends: List[Dict[str, Any]] = []

    def ensure_stock(ticker: str) -> Dict[str, Any]:
        t = ticker.strip().upper()
        if t not in stocks:
            stocks[t] = {
                "ticker": t,
                "share_uri": f"ismo:{t}_Share",
                "issuer_uri": f"ismo:PT_{t}",
                "display_code": t,
                "issuer_name": None,
                "issuer_rdf_type": "ismo:ConventionalIssuer",
                "business_activity_uri": "ismo:Usaha_Halal_Umum",
                "sector_idx_ic_uri": None,
                "sector_name": None,
                "subsector": None,
                "industry": None,
                "main_business_activity": None,
                "listing_date": None,
                "listed_on_board": None,
                "traded_with_mechanism": None,
                "reference_price_idr": None,
                "special_notations": [],
                "special_notation_uris": [],
                "notation_detail_reason": None,
                "in_ojk_des": False,
                "des_uri": None,
                "des_category": None,
                "included_in_index": [],
                "corporate_action_uris": [],
                "dividends": [],
            }
        return stocks[t]

    # 1. Muat 944 saham dasar (papan + harga penutupan) dari ismo_market_normalized.json
    #    Catatan: sengaja TIDAK menyalin hasSpecialNotation dari file ini karena ada bug INAF.ABDFIKMNX
    if market_norm:
        for sh in market_norm.get("shares", []):
            t = (sh.get("tickerSymbol") or "").strip().upper()
            if not re.fullmatch(r"[A-Z]{4}", t):
                continue
            rec = ensure_stock(t)
            rec["issuer_name"] = pick_better_name(rec["issuer_name"], sh.get("issuerName"))
            rec["listing_date"] = normalize_date_iso(sh.get("listingDate")) or rec["listing_date"]
            rec["listed_on_board"] = normalize_board(sh.get("listedOnBoard")) or rec["listed_on_board"]
            ref_p = clean_positive_number(sh.get("referencePrice"))
            if ref_p is not None:
                rec["reference_price_idr"] = ref_p

    # 2. Gabungkan data DES OJK (656 saham syariah: 7 Kategori I + 649 Kategori II)
    cat1_tickers = set()
    des_doc_ref = None
    if ojk_des:
        des_doc_ref = ojk_des.get("document_reference")
        for item in ojk_des.get("category_1_sharia_issuers", []):
            t = item["ticker"].strip().upper()
            cat1_tickers.add(t)
            rec = ensure_stock(t)
            # Ambil nama bersih dari raw_line "1 BANK PT Bank Aladin Syariah Tbk"
            m_name = re.search(rf"\b{t}\b\s+(.+)$", item.get("raw_line", ""))
            if m_name:
                rec["issuer_name"] = pick_better_name(rec["issuer_name"], m_name.group(1), prefer_candidate=True)

        for item in ojk_des.get("sample_category_2_entries", []):
            t = item["ticker"].strip().upper()
            rec = ensure_stock(t)
            m_name = re.search(rf"\b{t}\b\s+(.+)$", item.get("raw_line", ""))
            if m_name:
                rec["issuer_name"] = pick_better_name(rec["issuer_name"], m_name.group(1))

        for t in ojk_des.get("all_sharia_tickers", []):
            t = t.strip().upper()
            if not re.fullmatch(r"[A-Z]{4}", t):
                continue
            rec = ensure_stock(t)
            rec["in_ojk_des"] = True
            rec["des_uri"] = "ismo:DES_Periodik_2025_II"
            rec["des_category"] = (
                "ShariaIssuerShare" if t in cat1_tickers else "ScreenedShariaShare"
            )
            if "ismo:Indeks_ISSI" not in rec["included_in_index"]:
                rec["included_in_index"].append("ismo:Indeks_ISSI")

    # 3. Gabungkan detail emiten, sektor IDX-IC & dividen langsung dari idx_emiten_detail_apis.json
    if emiten_apis:
        for ticker_key, entries in emiten_apis.items():
            t = ticker_key.strip().upper()
            if not re.fullmatch(r"[A-Z]{4}", t):
                continue
            rec = ensure_stock(t)
            for entry in entries:
                data = entry.get("data") or {}
                profiles = data.get("Profiles") or []
                if profiles:
                    prof = profiles[0]
                    rec["issuer_name"] = pick_better_name(
                        rec["issuer_name"], prof.get("NamaEmiten"), prefer_candidate=True
                    )
                    rec["sector_name"] = clean_issuer_name(prof.get("Sektor")) or rec["sector_name"]
                    rec["sector_idx_ic_uri"] = normalize_sector_uri(prof.get("Sektor")) or rec["sector_idx_ic_uri"]
                    rec["subsector"] = clean_issuer_name(prof.get("SubSektor")) or rec["subsector"]
                    rec["industry"] = clean_issuer_name(prof.get("Industri")) or rec["industry"]
                    rec["main_business_activity"] = (
                        clean_issuer_name(prof.get("KegiatanUsahaUtama")) or rec["main_business_activity"]
                    )
                    rec["listing_date"] = normalize_date_iso(prof.get("TanggalPencatatan")) or rec["listing_date"]
                    api_board = normalize_board(prof.get("PapanPencatatan"))
                    # Jangan timpa Papan_Pemantauan_Khusus dengan data profil lama
                    if api_board and rec["listed_on_board"] != "ismo:Papan_Pemantauan_Khusus":
                        rec["listed_on_board"] = api_board

                raw_divs = data.get("Dividen") or []
                if raw_divs and not rec["dividends"]:
                    divs = parse_emiten_dividends(t, raw_divs)
                    rec["dividends"] = divs
                    for dv in divs:
                        rec["corporate_action_uris"].append(dv["uri"])
                        all_dividends.append(dv)

    # 4. Fallback DOM profil emiten (hanya mengisi field yang masih kosong)
    if emiten_dom:
        for ticker_key, pdata in emiten_dom.items():
            t = ticker_key.strip().upper()
            if t not in stocks:
                continue
            rec = stocks[t]
            fields = pdata.get("extracted_fields") or []
            for i, val in enumerate(fields):
                low = val.strip().lower()
                if i + 1 >= len(fields):
                    continue
                nxt = fields[i + 1].strip()
                if low == "sektor" and not rec["sector_idx_ic_uri"]:
                    rec["sector_name"] = nxt
                    rec["sector_idx_ic_uri"] = normalize_sector_uri(nxt)
                elif low == "bidang usaha utama" and not rec["main_business_activity"]:
                    rec["main_business_activity"] = nxt
                elif low == "papan pencatatan" and not rec["listed_on_board"]:
                    rec["listed_on_board"] = normalize_board(nxt)

    # 5. Gabungkan saham ber-notasi khusus secara BERSIH dari ismo_clean_dataset.json & idx_dom_raw.json
    #    (kolom 2 di idx_dom_raw berisi kode dipisah koma: "X", "L,Y", "M,L,Y")
    if clean_ds:
        for item in clean_ds.get("flagged_stocks_sample", []):
            t = item["ticker"].strip().upper()
            rec = ensure_stock(t)
            rec["issuer_name"] = pick_better_name(rec["issuer_name"], item.get("issuer_name"))
            for code in item.get("notations", []):
                c = code.strip().upper()
                if c in NOTATION_CATEGORY_MAP and c not in rec["special_notations"]:
                    rec["special_notations"].append(c)
            if item.get("detail_reason"):
                rec["notation_detail_reason"] = item["detail_reason"].strip()

    if dom_raw:
        # 5a. Baris saham notasi khusus (4 kolom: [display_code, issuer, "M,L,Y", reason])
        for row in dom_raw.get("notasi_khusus", {}).get("table_rows", []):
            if len(row) >= 3:
                m_tick = re.match(r"^([A-Z]{4})(?:\.([A-Z]+))?$", row[0].strip().upper())
                if not m_tick:
                    continue
                t = m_tick.group(1)
                rec = ensure_stock(t)
                rec["issuer_name"] = pick_better_name(rec["issuer_name"], row[1])
                raw_codes = [c.strip().upper() for c in re.split(r"[,;\s]+", row[2]) if c.strip()]
                for c in raw_codes:
                    if c in NOTATION_CATEGORY_MAP and c not in rec["special_notations"]:
                        rec["special_notations"].append(c)
                if len(row) >= 4 and row[3].strip():
                    rec["notation_detail_reason"] = row[3].strip()

        # 5b. Baris daftar_saham DOM (untuk melengkapi nama/tanggal/papan jika ada yang kosong)
        for row in dom_raw.get("daftar_saham", {}).get("table_rows", []):
            if len(row) >= 5 and re.fullmatch(r"[A-Z]{4}", row[0].strip().upper()):
                rec = ensure_stock(row[0].strip().upper())
                rec["issuer_name"] = pick_better_name(rec["issuer_name"], row[1])
                rec["listing_date"] = rec["listing_date"] or normalize_date_iso(row[2])
                dom_board = normalize_board(row[4])
                if dom_board and not rec["listed_on_board"]:
                    rec["listed_on_board"] = dom_board

    # 6. Finalisasi & Penjagaan Konsistensi Logika OWL + SWRL ISMO
    for t, rec in stocks.items():
        # Tambah konstituen indeks acuan
        for idx_name, members in KNOWN_INDEX_CONSTITUENTS.items():
            idx_uri = f"ismo:{idx_name}"
            if t in members and idx_uri not in rec["included_in_index"]:
                rec["included_in_index"].append(idx_uri)
        rec["included_in_index"].sort()

        # Sinkronisasi dua arah Notasi X <-> Papan_Pemantauan_Khusus (SWRL Rule 5 & 12)
        if "X" in rec["special_notations"]:
            rec["listed_on_board"] = "ismo:Papan_Pemantauan_Khusus"
        elif rec["listed_on_board"] == "ismo:Papan_Pemantauan_Khusus":
            if "X" not in rec["special_notations"]:
                rec["special_notations"].append("X")

        # Sinkronisasi Notasi I/K -> Papan_Ekonomi_Baru (SWRL Rule 13 & 14)
        if ("I" in rec["special_notations"] or "K" in rec["special_notations"]) and "X" not in rec["special_notations"]:
            rec["listed_on_board"] = "ismo:Papan_Ekonomi_Baru"

        # Urutkan notasi, bentuk URI & display_code bersih
        rec["special_notations"] = sorted(set(rec["special_notations"]))
        rec["special_notation_uris"] = [f"ismo:Notasi_{c}" for c in rec["special_notations"]]
        if rec["special_notations"]:
            rec["display_code"] = f"{t}.{''.join(rec['special_notations'])}"
        else:
            rec["display_code"] = t

        # Mekanisme perdagangan (selaras SWRL Rule 7)
        if rec["listed_on_board"] == "ismo:Papan_Pemantauan_Khusus":
            rec["traded_with_mechanism"] = "ismo:Mekanisme_Full_Call_Auction"
        elif rec["listed_on_board"]:
            rec["traded_with_mechanism"] = "ismo:Mekanisme_Continuous_Auction"

        # Klasifikasi Emiten & Aktivitas Usaha Syariah/Konvensional
        cls_info = classify_issuer_and_activity(
            ticker=t,
            issuer_name=rec["issuer_name"],
            main_business=rec["main_business_activity"],
            subsector=rec["subsector"],
            in_ojk_des=rec["in_ojk_des"],
            is_cat1_sharia_issuer=(t in cat1_tickers),
        )
        rec["issuer_rdf_type"] = cls_info["issuer_rdf_type"]
        rec["business_activity_uri"] = cls_info["business_activity_uri"]

        if not rec["issuer_name"]:
            rec["issuer_name"] = f"PT {t} Tbk"

    sorted_stocks = [stocks[k] for k in sorted(stocks.keys())]
    notations_catalog = parse_special_notations_catalog(clean_ds, dom_raw)
    idx_ic_sectors = parse_idx_ic_sectors(concepts_raw, emiten_apis)
    sharia_rules = parse_sharia_rules(concepts_raw, clean_ds)

    master = {
        "metadata": {
            "ontology_name": "ISMO (Indonesian Stock Market Ontology)",
            "namespace": "http://www.semanticweb.org/ismo/ontologies/2026/ismo#",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "total_stocks": len(sorted_stocks),
            "total_sharia_des_stocks": sum(1 for s in sorted_stocks if s["in_ojk_des"]),
            "total_cat1_sharia_issuers": len(cat1_tickers),
            "total_with_board": sum(1 for s in sorted_stocks if s["listed_on_board"]),
            "total_with_reference_price": sum(1 for s in sorted_stocks if s["reference_price_idr"] is not None),
            "total_with_sector": sum(1 for s in sorted_stocks if s["sector_idx_ic_uri"]),
            "total_flagged_stocks": sum(1 for s in sorted_stocks if s["special_notations"]),
            "total_watchlist_fca_stocks": sum(
                1 for s in sorted_stocks if s["listed_on_board"] == "ismo:Papan_Pemantauan_Khusus"
            ),
            "total_dividends": len(all_dividends),
            "total_special_notations_catalog": len(notations_catalog),
            "total_idx_ic_sectors": len(idx_ic_sectors),
        },
        "des_ojk_metadata": {
            "periodic_des_uri": "ismo:DES_Periodik_2025_II",
            "incidental_des_uri": "ismo:DES_Insidentil_OJK",
            "document_reference": des_doc_ref or "KEP-28/D.04/2025",
            "published_by": "ismo:OJK",
            "screened_under_rule": "ismo:POJK_No_8_Tahun_2025",
            "category_1_sharia_issuers": sorted(cat1_tickers),
        },
        "sharia_screening_rules_ojk": sharia_rules,
        "listing_boards": LISTING_BOARDS_META,
        "idx_ic_sectors": idx_ic_sectors,
        "special_notations_catalog": notations_catalog,
        "corporate_actions": {
            "dividends": all_dividends,
        },
        "stocks": sorted_stocks,
    }
    return master


def main() -> None:
    master = build_master_dataset()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(master, f, indent=2, ensure_ascii=False)

    m = master["metadata"]
    print("\n=== SELESAI MERGE ISMO MASTER DATASET ===")
    print(f"Total saham unik          : {m['total_stocks']}")
    print(f"Saham DES OJK (Syariah)   : {m['total_sharia_des_stocks']} (Cat I: {m['total_cat1_sharia_issuers']})")
    print(f"Saham dgn Papan BEI       : {m['total_with_board']} (Watchlist FCA: {m['total_watchlist_fca_stocks']})")
    print(f"Saham dgn Reference Price : {m['total_with_reference_price']}")
    print(f"Saham dgn Sektor IDX-IC   : {m['total_with_sector']}")
    print(f"Saham ber-Notasi Khusus   : {m['total_flagged_stocks']} (Katalog: {m['total_special_notations_catalog']})")
    print(f"Total Dividen terekstrak  : {m['total_dividends']}")
    print(f"File tersimpan di         : {OUTPUT_PATH}")


if __name__ == "__main__":
    main()