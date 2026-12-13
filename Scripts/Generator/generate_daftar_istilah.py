from __future__ import annotations

import argparse
import json
import math
import os
from collections import Counter
from datetime import datetime
from pathlib import Path

import openpyxl
from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# ==============================================================================
# KONFIGURASI PATH & OPSI
# ==============================================================================

MASTER_JSON = "data/ismo_master_dataset.json"
OUT_XLSX = "data/Excel/ISMO_Daftar_Istilah_Lengkap.xlsx"
OUT_DOCX = "data/Docs/ISMO_Daftar_Istilah_Lengkap.docx"

# True  -> Word memuat lampiran seluruh 656 saham DES OJK
# False -> Word hanya memuat 7 emiten Kategori I (lengkapnya ada di Excel)
INCLUDE_ALL_656_IN_WORD = True

# Jumlah contoh saham per papan pencatatan pada tabel Word (Excel selalu lengkap)
PAPAN_SAMPLE_PER_BOARD = 6

BOOK_TABLE_TITLE = "Tabel 3.1 Daftar istilah penting di domain pasar saham Indonesia (IDX dan OJK DES)"

BULAN_ID = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

NOTATION_CLASS_LABEL = {
    "BankruptcyOrPKPUNotation": "Kepailitan & PKPU",
    "FinancialDistressNotation": "Kondisi Keuangan & Audit",
    "ComplianceReportingNotation": "Kepatuhan Pelaporan & Pencatatan",
    "RegulatorySanctionNotation": "Sanksi OJK & Hukum",
    "MultiVotingOrNewEconNotation": "Struktur Saham & Papan Ekonomi Baru",
    "SpecialMonitoringNotation": "Papan Pemantauan Khusus (FCA)",
}


# ==============================================================================
# HELPER UMUM
# ==============================================================================

def load_json(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"File tidak ditemukan: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def local(uri):
    """'ismo:Papan_Utama' -> 'Papan_Utama' (None tetap None)."""
    if not uri:
        return None
    return uri.split(":", 1)[1] if ":" in uri else uri


def to_dt(value):
    """String ISO '2026-04-20T00:00:00' -> datetime, atau None."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)[:19])
    except ValueError:
        return None


def to_num(value):
    """Float bulat -> int (agar Excel menyimpan angka bersih tanpa .0)."""
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def fmt_date_id(dt):
    """datetime -> '09 Des 1997' (dipakai pada tabel Word)."""
    if not dt:
        return "-"
    return f"{dt.day:02d} {BULAN_ID[dt.month - 1]} {dt.year}"


def fmt_money_short(total):
    if total >= 1e12:
        return f"Rp{total / 1e12:,.2f} T"
    if total >= 1e9:
        return f"Rp{total / 1e9:,.2f} M"
    if total >= 1e6:
        return f"Rp{total / 1e6:,.2f} Jt"
    return f"Rp{total:,.0f}"


def fmt_div(div):
    """Ringkas nilai dividen: 'Rp66/saham (Total Rp6.16 T)' / 'Total Rp31.47 T' / '-'."""
    if not div:
        return "-"
    dps = div.get("dividend_per_share_idr") or 0.0
    total = div.get("total_cash_dividend_idr") or 0.0
    parts = []
    if dps > 0:
        parts.append(f"Rp{dps:,.0f}/saham")
    if total > 0:
        parts.append(f"Total {fmt_money_short(total)}")
    if not parts:
        return "-"
    return " | ".join(parts)


def latest_dividend(stock):
    divs = stock.get("dividends") or []
    if not divs:
        return {}
    return max(divs, key=lambda d: d.get("ex_date") or "")


def categorize_notation(notation):
    cls = local(notation.get("rdf_type")) or ""
    return NOTATION_CLASS_LABEL.get(cls, "Lainnya")


# ==============================================================================
# PENYUSUNAN DATA
# ==============================================================================

def build_book_style_terms(master, key_issuers):
    """Daftar istilah 2 kolom bergaya buku, disinkronkan dengan Bab 1, 4, dan 5."""
    stocks = master["stocks"]
    notations = master["special_notations_catalog"]
    cat1 = master["des_ojk_metadata"].get("category_1_sharia_issuers", [])

    sectors = [s["label"] for s in master["idx_ic_sectors"]]
    key_tickers = [i["ticker"] for i in key_issuers]
    cat1_extra = [t for t in cat1 if t not in key_tickers][:3]
    flagged_codes = [s["display_code"] for s in stocks if s.get("special_notations")][:5]
    highlight_notations = [
        f"Notasi {n['notation_code']}"
        for n in notations
        if n["notation_code"] in ("B", "M", "E", "L", "Y", "F", "X", "P")
    ]

    raw_terms = [
        # Entitas, Regulator & Indeks
        "Bursa Efek Indonesia", "Otoritas Jasa Keuangan", "Emiten", "Saham_tercatat",
        "Indeks_saham", "IHSG", "LQ45", "ISSI", "JII", "JII70", "Sektor_IDX_IC", *sectors,
        # Papan Pencatatan & Mekanisme Perdagangan
        "Papan_pencatatan", "Papan Utama", "Papan Pengembangan", "Papan Akselerasi",
        "Papan Ekonomi Baru", "Papan Pemantauan Khusus", "Continuous Auction",
        "Full Call Auction", "Auto_rejection",
        # Notasi Khusus
        "Notasi_khusus", *highlight_notations,
        # Aksi Korporasi & Dividen
        "Aksi_korporasi", "Dividen_tunai", "Dividen_interim", "Stock Split", "Rights Issue",
        "Cum Date", "Ex Date", "Recording Date", "Payment Date", "Penyesuaian_harga_ex_dividend",
        # Kepatuhan Syariah & OJK DES
        "Daftar_Efek_Syariah", "DES Periodik", "DES Insidentil", "Saham_syariah",
        "Saham_non_syariah", "Emiten_syariah_Kategori_I", "Saham_lolos_screening_Kategori_II",
        "Efek_syariah_lain", "Rasio_utang_berbasis_bunga", "Rasio_pendapatan_non_halal",
        "Kegiatan_usaha_ribawi", "Perjudian_maisir", "Ketidakpastian_gharar",
        "Barang_jasa_haram", "POJK_No_8_Tahun_2025",
        # Contoh entitas nyata dari dataset
        *key_tickers, *cat1_extra, *flagged_codes,
    ]
    return list(dict.fromkeys(raw_terms))


def prepare_all_datasets(master):
    stocks = master["stocks"]
    notations = master["special_notations_catalog"]
    sectors = master["idx_ic_sectors"]
    dividends = master["corporate_actions"]["dividends"]
    rules = master["sharia_screening_rules_ojk"]
    des_meta = master["des_ojk_metadata"]
    boards = {b["uri"]: b["label"] for b in master["listing_boards"]}

    doc_ref = des_meta.get("document_reference", "KEP-28/D.04/2025")
    cat1_set = set(des_meta.get("category_1_sharia_issuers", []))

    def board_label(uri):
        return boards.get(uri, "-") if uri else "-"

    key_issuers = [s for s in stocks if s.get("sector_idx_ic_uri")]
    flagged = [s for s in stocks if s.get("special_notations")]
    with_board = [s for s in stocks if s.get("listed_on_board")]
    des_stocks = [s for s in stocks if s.get("in_ojk_des")]

    book_terms = build_book_style_terms(master, key_issuers)

    # 1. MASTER_SAHAM -- sumber utama populasi ontologi (959 baris)
    t_master_hdr = [
        "Ticker", "Kode Tampil", "Nama Emiten", "URI Saham", "URI Emiten", "Tipe Emiten",
        "Kegiatan Usaha", "Sektor IDX-IC", "Subsektor", "Industri", "Usaha Utama",
        "Tanggal Pencatatan", "Papan", "Mekanisme Perdagangan", "Harga Referensi (Rp)",
        "Notasi", "Masuk DES OJK", "Kategori DES", "Indeks", "Aksi Korporasi",
        "Alasan Notasi (IDX)",
    ]
    t_master_rows = []
    for s in stocks:
        t_master_rows.append([
            s["ticker"],
            s.get("display_code") or s["ticker"],
            s.get("issuer_name"),
            local(s["share_uri"]),
            local(s["issuer_uri"]),
            local(s.get("issuer_rdf_type")),
            local(s.get("business_activity_uri")),
            local(s.get("sector_idx_ic_uri")),
            s.get("subsector"),
            s.get("industry"),
            s.get("main_business_activity"),
            to_dt(s.get("listing_date")),
            local(s.get("listed_on_board")),
            local(s.get("traded_with_mechanism")),
            to_num(s.get("reference_price_idr")),
            ", ".join(s.get("special_notations") or []) or None,
            "Ya" if s.get("in_ojk_des") else "Tidak",
            s.get("des_category"),
            ", ".join(local(i) for i in (s.get("included_in_index") or [])) or None,
            ", ".join(local(a) for a in (s.get("corporate_action_uris") or [])) or None,
            (s.get("notation_detail_reason") or "").replace("\n", " | ") or None,
        ])

    # 2. Profil Emiten Kunci + Jadwal Dividen terbaru
    t_emiten_hdr = [
        "Ticker", "Nama Emiten", "Papan", "Sektor IDX-IC", "Status DES OJK",
        "Usaha Utama", "Cum Date", "Ex Date", "Recording Date", "Payment Date", "Nilai Dividen",
    ]
    t_emiten_rows = []
    for s in key_issuers:
        div = latest_dividend(s)
        t_emiten_rows.append([
            s["ticker"], s["issuer_name"], board_label(s.get("listed_on_board")),
            s.get("sector_name") or "-",
            "Syariah (DES)" if s.get("in_ojk_des") else "Non-Syariah",
            s.get("main_business_activity") or "-",
            to_dt(div.get("cum_date")), to_dt(div.get("ex_date")),
            to_dt(div.get("recording_date")), to_dt(div.get("payment_date")),
            fmt_div(div),
        ])

    # 3. Katalog Notasi Khusus BEI
    t_notasi_hdr = ["Kode", "Kategori Peringatan", "Arti Resmi Notasi Khusus (IDX)", "URI Notasi", "Kelas Notasi"]
    t_notasi_rows = [
        [n["notation_code"], categorize_notation(n), n["notation_meaning"],
         local(n["uri"]), local(n["rdf_type"])]
        for n in notations
    ]

    # 4. Emiten Ber-Notasi Khusus + irisan DES
    t_flagged_hdr = [
        "Kode Tampil", "Ticker", "Nama Emiten", "Notasi", "Pemantauan Khusus (X)",
        "Masuk DES OJK", "Rincian Alasan (IDX)",
    ]
    t_flagged_rows = [
        [
            s["display_code"], s["ticker"], s["issuer_name"], ", ".join(s["special_notations"]),
            "Ya (FCA)" if local(s.get("listed_on_board")) == "Papan_Pemantauan_Khusus" else "Tidak",
            "Ya" if s.get("in_ojk_des") else "Tidak",
            (s.get("notation_detail_reason") or "-").replace("\n", " | "),
        ]
        for s in flagged
    ]

    # 5. Papan Pencatatan -- seluruh saham yang memiliki papan
    t_papan_hdr = ["Ticker", "Nama Emiten", "Tanggal Pencatatan", "Papan Pencatatan (IDX)", "Masuk DES OJK"]
    t_papan_rows = [
        [s["ticker"], s["issuer_name"], to_dt(s.get("listing_date")),
         board_label(s["listed_on_board"]), "Ya" if s.get("in_ojk_des") else "Tidak"]
        for s in with_board
    ]

    # 6. Sektor IDX-IC
    sector_count = Counter(s.get("sector_idx_ic_uri") for s in stocks)
    t_sektor_hdr = ["Kode", "Sektor IDX-IC", "Jumlah Saham di Dataset", "Deskripsi", "URI Sektor"]
    t_sektor_rows = [
        [sec.get("code") or "-", sec["label"], sector_count.get(sec["uri"], 0),
         sec.get("description") or "-", local(sec["uri"])]
        for sec in sectors
    ]

    # 7. Dividen
    t_div_hdr = [
        "Ticker", "Jenis Dividen", "Tahun Fiskal", "Cum Date", "Ex Date", "Recording Date",
        "Payment Date", "Dividen per Saham (Rp)", "Total Dividen Tunai (Rp)",
        "URI Dividen", "URI Saham", "Efek Harga",
    ]
    t_div_rows = [
        [
            d["ticker"], local(d["rdf_type"]), d.get("fiscal_year"),
            to_dt(d.get("cum_date")), to_dt(d.get("ex_date")),
            to_dt(d.get("recording_date")), to_dt(d.get("payment_date")),
            to_num(d.get("dividend_per_share_idr")), to_num(d.get("total_cash_dividend_idr")),
            local(d["uri"]), local(d["share_uri"]), local(d.get("triggers_price_effect")),
        ]
        for d in dividends
    ]

    # 8. Kriteria POJK No. 8 Tahun 2025
    t_pojk_hdr = ["Aspek Kriteria Syariah (POJK No. 8 Tahun 2025)", "Ketentuan Resmi"]
    t_pojk_rows = [
        ["Dasar Regulasi", rules.get("regulation_ref", "POJK No. 8 Tahun 2025")],
        ["Jadwal Evaluasi DES Periodik", rules.get("des_periodic_schedule", "Mei dan November setiap tahun")],
        ["Maks. Rasio Utang Berbasis Bunga / Total Aset",
         f"{round(rules['max_debt_ratio_threshold'] * 100)}% "
         f"(target bertahap 10 tahun: {round(rules['future_debt_ratio_target_10y'] * 100)}%)"],
        ["Maks. Rasio Pendapatan Non-Halal / Total Pendapatan",
         f"{round(rules['max_non_halal_ratio_threshold'] * 100)}% (pembaruan dari batas lama 10%)"],
        ["Kegiatan Usaha Terlarang", " | ".join(rules.get("prohibited_activities", []))],
    ]

    # 9. DES OJK
    t_des_hdr = ["No", "Kode Saham", "Kategori DES OJK", "Referensi Sumber"]
    t_des_rows = [
        [
            idx, s["ticker"],
            "Kategori I (Sharia Issuer)" if s["ticker"] in cat1_set else "Kategori II (Screened Sharia)",
            doc_ref,
        ]
        for idx, s in enumerate(sorted(des_stocks, key=lambda x: x["ticker"]), start=1)
    ]

    # Format: nama -> (header, rows, lebar kolom Excel, kolom rata tengah (1-based))
    datasets = {
        "Master_Saham": (t_master_hdr, t_master_rows,
                         [10, 12, 36, 18, 18, 18, 28, 26, 24, 24, 30, 14, 24, 28, 14, 12, 12, 20, 24, 24, 50],
                         [1, 2, 6, 12, 15, 16, 17]),
        "Emiten_Kunci": (t_emiten_hdr, t_emiten_rows, [10, 34, 18, 22, 16, 30, 13, 13, 14, 14, 26],
                         [1, 3, 5, 7, 8, 9, 10]),
        "Notasi_Khusus": (t_notasi_hdr, t_notasi_rows, [10, 32, 82, 16, 32], [1, 2]),
        "Emiten_Notasi": (t_flagged_hdr, t_flagged_rows, [14, 10, 34, 14, 20, 15, 65],
                          [1, 2, 4, 5, 6]),
        "Papan_Pencatatan": (t_papan_hdr, t_papan_rows, [10, 40, 18, 26, 15], [1, 3, 4, 5]),
        "Sektor_IDX_IC": (t_sektor_hdr, t_sektor_rows, [8, 34, 14, 90, 36], [1, 3]),
        "Dividen": (t_div_hdr, t_div_rows, [10, 22, 12, 13, 13, 14, 14, 18, 24, 26, 18, 30],
                    [1, 3, 4, 5, 6, 7]),
        "Kriteria_POJK_2025": (t_pojk_hdr, t_pojk_rows, [46, 90], []),
        "DES_OJK_656_Saham": (t_des_hdr, t_des_rows, [8, 14, 30, 60], [1, 2, 3]),
    }
    return book_terms, datasets, key_issuers


# ==============================================================================
# EXCEL
# ==============================================================================

def write_book_style_excel_sheet(wb, book_terms):
    """Sheet Daftar_Istilah persis format 2 kolom bullet seperti di buku."""
    ws = wb.create_sheet("Daftar_Istilah")
    black_thin = Side(style="thin", color="000000")

    ws.merge_cells("A1:B1")
    ws["A1"] = BOOK_TABLE_TITLE
    ws["A1"].font = Font(name="Calibri", size=11, bold=False, color="000000")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28

    ws["A2"] = "Daftar istilah"
    ws["B2"] = "Daftar istilah"
    for col_letter in ("A", "B"):
        c = ws[f"{col_letter}2"]
        c.font = Font(name="Calibri", size=11, bold=True, color="000000")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(left=black_thin, right=black_thin, top=black_thin, bottom=black_thin)
    ws.row_dimensions[2].height = 24

    mid = math.ceil(len(book_terms) / 2)
    left_terms = book_terms[:mid]
    right_terms = book_terms[mid:]

    for idx in range(mid):
        row_num = 3 + idx
        is_last = idx == mid - 1
        left_val = f"•   {left_terms[idx]}"
        right_val = f"•   {right_terms[idx]}" if idx < len(right_terms) else ""

        c_left = ws.cell(row=row_num, column=1, value=left_val)
        c_right = ws.cell(row=row_num, column=2, value=right_val)

        bottom_side = black_thin if is_last else None
        for c in (c_left, c_right):
            c.font = Font(name="Calibri", size=10.5, color="000000")
            c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
            c.border = Border(left=black_thin, right=black_thin, bottom=bottom_side)
        ws.row_dimensions[row_num].height = 19

    ws.column_dimensions["A"].width = 42
    ws.column_dimensions["B"].width = 42
    ws.views.sheetView[0].showGridLines = False


NUMBER_HEADERS = {
    "Harga Referensi (Rp)": "#,##0",
    "Dividen per Saham (Rp)": "#,##0.##",
    "Total Dividen Tunai (Rp)": "#,##0",
    "Jumlah Saham di Dataset": "#,##0",
}


def export_excel(book_terms, datasets, master, out_path):
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    wb = openpyxl.Workbook()

    navy_fill = PatternFill("solid", fgColor="1E3A5F")
    zebra_fill = PatternFill("solid", fgColor="F8FAFC")
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    green_fill = PatternFill("solid", fgColor="DCFCE7")
    rose_fill = PatternFill("solid", fgColor="FEE2E2")
    amber_fill = PatternFill("solid", fgColor="FEF3C7")

    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    f_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    f_body = Font(name="Calibri", size=10, color="0F172A")
    f_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")

    meta = master["metadata"]
    des_meta = master["des_ojk_metadata"]
    cat1 = des_meta.get("category_1_sharia_issuers", [])
    n_des = meta.get("total_sharia_des_stocks", 0)

    # --- Sheet Ringkasan ---
    ws_sum = wb.active
    ws_sum.title = "Ringkasan"
    summary_headers = ["Metrik Dataset ISMO (Tahap 3)", "Jumlah", "Keterangan"]
    summary_rows = [
        ["Total Istilah Domain (Format Buku)", len(book_terms), "Sheet Daftar_Istilah (Tabel 3.1)"],
        ["Total Saham Tercatat di Dataset", meta.get("total_stocks", len(master["stocks"])), "Sheet Master_Saham (sumber populasi ontologi)"],
        ["Emiten Kunci Terprofil (+Sektor & Dividen)", len(datasets["Emiten_Kunci"][1]), "Sheet Emiten_Kunci"],
        ["Katalog Notasi Khusus BEI", meta.get("total_special_notations_catalog", 0), "Sheet Notasi_Khusus"],
        ["Emiten Ber-Notasi Khusus", meta.get("total_flagged_stocks", 0), "Sheet Emiten_Notasi"],
        ["  - di Papan Pemantauan Khusus (FCA)", meta.get("total_watchlist_fca_stocks", 0), "Notasi X"],
        ["Saham dengan Papan Pencatatan", meta.get("total_with_board", 0), "Sheet Papan_Pencatatan"],
        ["Saham dengan Harga Referensi", meta.get("total_with_reference_price", 0), "Sheet Master_Saham"],
        ["Sektor IDX-IC", meta.get("total_idx_ic_sectors", 0), "Sheet Sektor_IDX_IC"],
        ["Aksi Korporasi Dividen", meta.get("total_dividends", 0), "Sheet Dividen"],
        ["Total Saham Syariah DES OJK", n_des, des_meta.get("document_reference", "KEP-28/D.04/2025")],
        ["  - Kategori I (Emiten Syariah Penuh)", meta.get("total_cat1_sharia_issuers", len(cat1)), ", ".join(cat1)],
        ["  - Kategori II (Lolos Screening)", n_des - len(cat1), "Sheet DES_OJK_656_Saham"],
    ]

    ws_sum.append(summary_headers)
    for cell in ws_sum[1]:
        cell.fill, cell.font, cell.border = navy_fill, f_hdr, border
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws_sum.row_dimensions[1].height = 24

    for idx, r in enumerate(summary_rows, start=2):
        ws_sum.append(r)
        rf = zebra_fill if idx % 2 == 1 else white_fill
        for c_i, cell in enumerate(ws_sum[idx], start=1):
            cell.fill, cell.border = rf, border
            cell.font = f_bold if c_i in (1, 2) else f_body
            cell.alignment = Alignment(horizontal="center" if c_i == 2 else "left", vertical="center")
        ws_sum.row_dimensions[idx].height = 21

    for col_l, w in [("A", 44), ("B", 14), ("C", 56)]:
        ws_sum.column_dimensions[col_l].width = w
    ws_sum.freeze_panes = "A2"

    write_book_style_excel_sheet(wb, book_terms)

    # --- Sheet data ---
    for sheet_name, (headers, rows, widths, center_cols) in datasets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(headers)
        ws.row_dimensions[1].height = 28
        for cell in ws[1]:
            cell.fill, cell.font, cell.border = navy_fill, f_hdr, border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        center_set = set(center_cols)
        num_fmt = {i: NUMBER_HEADERS[h] for i, h in enumerate(headers, start=1) if h in NUMBER_HEADERS}

        for r_idx, row_data in enumerate(rows, start=2):
            ws.append(row_data)
            rf = zebra_fill if r_idx % 2 == 1 else white_fill
            for c_idx, cell in enumerate(ws[r_idx], start=1):
                cell.fill, cell.border = rf, border
                cell.font = f_bold if c_idx == 1 else f_body
                is_number = isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool)
                cell.alignment = Alignment(
                    horizontal="center" if c_idx in center_set else ("right" if is_number else "left"),
                    vertical="center",
                    wrap_text=sheet_name not in ("Master_Saham",),
                )
                if isinstance(cell.value, datetime):
                    cell.number_format = "DD-MM-YYYY"
                elif c_idx in num_fmt:
                    cell.number_format = num_fmt[c_idx]

        for c_idx, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(c_idx)].width = w

        ws.freeze_panes = "B2" if sheet_name == "Master_Saham" else "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

        if rows:
            rng = f"A2:{get_column_letter(len(headers))}{len(rows) + 1}"
            for text, fill, color in [
                ("Syariah (DES)", green_fill, "166534"),
                ("Ya", green_fill, "166534"),
                ("Non-Syariah", rose_fill, "991B1B"),
                ("Ya (FCA)", amber_fill, "92400E"),
            ]:
                ws.conditional_formatting.add(
                    rng,
                    CellIsRule(operator="equal", formula=[f'"{text}"'], fill=fill,
                               font=Font(bold=True, color=color)),
                )

    wb.save(out_path)
    print(f"[OK] Excel lengkap tersimpan di: {out_path}")


# ==============================================================================
# WORD
# ==============================================================================

def set_docx_cell_bg(cell, hex_color):
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{hex_color}"/>'))


def set_docx_cell_margins(cell, top=100, bottom=100, left=140, right=140):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side_name, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side_name}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def set_book_table_borders(table):
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:bottom w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:left w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:right w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:insideH w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'  <w:insideV w:val="single" w:sz="6" w:space="0" w:color="000000"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def add_book_style_term_table(doc, book_terms):
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(8)
    p_cap.paragraph_format.space_after = Pt(4)
    p_cap.paragraph_format.keep_with_next = True
    r_cap = p_cap.add_run(BOOK_TABLE_TITLE)
    r_cap.font.name = "Arial"
    r_cap.font.size = Pt(10.5)
    r_cap.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    tbl = doc.add_table(rows=2, cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    set_book_table_borders(tbl)

    for col_idx in range(2):
        cell = tbl.rows[0].cells[col_idx]
        cell.width = Cm(8.5)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_docx_cell_margins(cell, top=80, bottom=80, left=120, right=120)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run("Daftar istilah")
        run.font.name = "Arial"
        run.font.size = Pt(10)
        run.bold = True
        run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    mid = math.ceil(len(book_terms) / 2)
    columns_data = [book_terms[:mid], book_terms[mid:]]

    for col_idx, col_items in enumerate(columns_data):
        cell = tbl.rows[1].cells[col_idx]
        cell.width = Cm(8.5)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
        set_docx_cell_margins(cell, top=110, bottom=110, left=160, right=120)

        for item_idx, term in enumerate(col_items):
            p = cell.paragraphs[0] if item_idx == 0 else cell.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.75)
            p.paragraph_format.first_line_indent = Cm(-0.55)
            p.paragraph_format.tab_stops.add_tab_stop(Cm(0.75), WD_TAB_ALIGNMENT.LEFT)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.15
            run = p.add_run(f"•\t{term}")
            run.font.name = "Arial"
            run.font.size = Pt(10)
            run.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    doc.add_paragraph("")


def cell_text(val):
    """Konversi nilai sel ke teks untuk Word."""
    if val is None:
        return "-"
    if isinstance(val, datetime):
        return fmt_date_id(val)
    if isinstance(val, float):
        return f"{val:,.0f}" if val.is_integer() else f"{val:,.2f}"
    if isinstance(val, int) and not isinstance(val, bool):
        return str(val)
    text = str(val).strip()
    return text or "-"


def add_data_table(doc, headers, rows, center_cols, excel_widths, total_cm, font_pt=8.2):
    """Tabel data bergaya navy; lebar kolom proporsional terhadap lebar Excel."""
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False

    scale = total_cm / float(sum(excel_widths))
    col_cm = [Cm(w * scale) for w in excel_widths]
    for i, w in enumerate(col_cm):  # perbarui <w:tblGrid> agar Word/LibreOffice menghormati lebar kolom
        tbl.columns[i].width = w

    hdr_row = tbl.rows[0]
    hdr_row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, h in enumerate(headers):
        c = hdr_row.cells[i]
        c.width = col_cm[i]
        c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_docx_cell_bg(c, "1E3A5F")
        p = c.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = p.add_run(str(h))
        run.bold = True
        run.font.size = Pt(8.5)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)

    center_set = set(center_cols)
    for r_i, row_data in enumerate(rows):
        row = tbl.rows[r_i + 1]
        bg = "F8FAFC" if r_i % 2 == 1 else "FFFFFF"
        for c_i, val in enumerate(row_data):
            c = row.cells[c_i]
            c.width = col_cm[c_i]
            c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_docx_cell_bg(c, bg)
            p = c.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if (c_i + 1) in center_set else WD_ALIGN_PARAGRAPH.LEFT
            run = p.add_run(cell_text(val))
            run.font.size = Pt(font_pt)
    return tbl


def sample_papan_rows(rows, per_board):
    """Ambil contoh baris per papan (urutan kemunculan papan dipertahankan)."""
    grouped = {}
    for r in rows:
        grouped.setdefault(r[3], []).append(r)
    sample = []
    for board_rows in grouped.values():
        sample.extend(board_rows[:per_board])
    return sample


def export_word(book_terms, datasets, master, out_path):
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    des_meta = master["des_ojk_metadata"]
    doc_ref = des_meta.get("document_reference", "KEP-28/D.04/2025")
    meta = master["metadata"]

    doc = Document()
    sec0 = doc.sections[0]
    sec0.page_width, sec0.page_height = Cm(21.0), Cm(29.7)
    for side in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(sec0, side, Cm(2.0))

    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)

    title = doc.add_heading("Tahap 3: Daftar Istilah & Hasil Akuisisi Data (ISMO)", level=1)
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    doc.add_paragraph(
        f"Sumber data: Bursa Efek Indonesia (idx.co.id) dan OJK Daftar Efek Syariah ({doc_ref}). "
        f"Dataset memuat {meta.get('total_stocks', len(master['stocks']))} saham tercatat, "
        f"termasuk {meta.get('total_sharia_des_stocks', 0)} saham syariah DES OJK."
    )

    add_book_style_term_table(doc, book_terms)

    # Tabel data lebar -> halaman landscape
    land = doc.add_section(WD_SECTION.NEW_PAGE)
    land.orientation = WD_ORIENT.LANDSCAPE
    land.page_width, land.page_height = Cm(29.7), Cm(21.0)
    for side in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(land, side, Cm(1.8))
    usable_cm = 29.7 - 2 * 1.8

    papan_hdr, papan_rows, papan_w, papan_c = datasets["Papan_Pencatatan"]
    papan_sample = sample_papan_rows(papan_rows, PAPAN_SAMPLE_PER_BOARD)

    sections = [
        ("Emiten_Kunci", "Tabel 3.2 Profil Emiten Kunci, Jadwal Dividen, dan Status DES OJK", None, None),
        ("Notasi_Khusus", f"Tabel 3.3 Katalog {len(datasets['Notasi_Khusus'][1])} Notasi Khusus BEI", 3, None),
        ("Emiten_Notasi", f"Tabel 3.4 Emiten Ber-Notasi Khusus dan Irisan DES OJK ({len(datasets['Emiten_Notasi'][1])} emiten)", None, None),
        ("Papan_Pencatatan",
         f"Tabel 3.5 Sampel Variasi Papan Pencatatan BEI ({len(papan_sample)} dari {len(papan_rows)} saham; lengkapnya pada sheet 'Papan_Pencatatan')",
         None, papan_sample),
        ("Kriteria_POJK_2025", "Tabel 3.6 Kriteria Screening Syariah (POJK No. 8 Tahun 2025)", None, None),
        ("Sektor_IDX_IC", "Tabel 3.7 Sektor IDX Industrial Classification (IDX-IC)", 4, None),
        ("Dividen", "Tabel 3.8 Jadwal Aksi Korporasi Dividen Tunai", None, None),
    ]
    # Kolom yang dipotong dari tabel Word (kolom teknis/URI hanya relevan di Excel)
    drop_cols = {
        "Notasi_Khusus": {"URI Notasi", "Kelas Notasi"},
        "Sektor_IDX_IC": {"URI Sektor", "Deskripsi"},
        "Dividen": {"URI Dividen", "URI Saham", "Efek Harga"},
    }

    for key, heading_text, _, override_rows in sections:
        headers, rows, widths, center_cols = datasets[key]
        rows = override_rows if override_rows is not None else rows
        drops = drop_cols.get(key, set())
        keep_idx = [i for i, h in enumerate(headers) if h not in drops]
        headers_k = [headers[i] for i in keep_idx]
        rows_k = [[r[i] for i in keep_idx] for r in rows]
        widths_k = [widths[i] for i in keep_idx]
        old_to_new = {old + 1: new + 1 for new, old in enumerate(keep_idx)}
        center_k = [old_to_new[c] for c in center_cols if c in old_to_new]

        doc.add_heading(heading_text, level=2)
        add_data_table(doc, headers_k, rows_k, center_k, widths_k, usable_cm)
        doc.add_paragraph("")

    des_headers, des_rows, des_widths, des_center = datasets["DES_OJK_656_Saham"]
    if INCLUDE_ALL_656_IN_WORD:
        doc.add_heading(f"Lampiran — Daftar Lengkap {len(des_rows)} Saham Syariah DES OJK", level=2)
        rows_to_write = des_rows
    else:
        doc.add_heading("Tabel 3.9 Daftar Emiten Syariah Penuh (Kategori I DES OJK)", level=2)
        doc.add_paragraph(
            f"Daftar lengkap seluruh {len(des_rows)} saham syariah (Kategori I & II) tersedia pada "
            f"sheet 'DES_OJK_656_Saham' di file Excel."
        )
        rows_to_write = [r for r in des_rows if "Kategori I " in r[2] or r[2].startswith("Kategori I (")]
    add_data_table(doc, des_headers, rows_to_write, des_center, des_widths, usable_cm * 0.8)

    doc.save(out_path)
    print(f"[OK] Word lengkap tersimpan di : {out_path}")


# ==============================================================================
# MAIN
# ==============================================================================

def resolve_json(path_arg):
    if path_arg:
        return path_arg
    for cand in (MASTER_JSON, "ismo_master_dataset.json"):
        if os.path.exists(cand):
            return cand
    return MASTER_JSON


def parse_args():
    ap = argparse.ArgumentParser(description="Generate Excel & Word Daftar Istilah ISMO dari ismo_master_dataset.json")
    ap.add_argument("--json", default=None, help=f"Path dataset master (default: {MASTER_JSON})")
    ap.add_argument("--xlsx", default=OUT_XLSX, help=f"Path output Excel (default: {OUT_XLSX})")
    ap.add_argument("--docx", default=OUT_DOCX, help=f"Path output Word (default: {OUT_DOCX})")
    return ap.parse_args()


def main():
    args = parse_args()
    master = load_json(resolve_json(args.json))
    book_terms, datasets, _ = prepare_all_datasets(master)
    export_excel(book_terms, datasets, master, args.xlsx)
    export_word(book_terms, datasets, master, args.docx)


if __name__ == "__main__":
    main()