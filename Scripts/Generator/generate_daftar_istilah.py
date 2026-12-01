import json
import math
import os
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import CellIsRule
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn, nsdecls

# --- KONFIGURASI PATH ---
CLEAN_JSON = "data/ismo_clean_dataset.json"
OJK_JSON = "data/ojk_des_parsed.json"
OUT_XLSX = "data/Excel/ISMO_Daftar_Istilah_Lengkap.xlsx"
OUT_DOCX = "data/Docs/ISMO_Daftar_Istilah_Lengkap.docx"

# Ubah ke False jika ingin Word lebih ringkas (hanya 7 emiten Kategori I DES)
INCLUDE_ALL_656_IN_WORD = True

BOOK_TABLE_TITLE = "Tabel 3.1 Daftar istilah penting di domain pasar saham Indonesia (IDX dan OJK DES)"


def load_json(path):
    if not os.path.exists(path):
        raise FileNotFoundError(f"File tidak ditemukan: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def fmt_div(div):
    if not div:
        return "-"
    dps = div.get("dividend_per_share_idr") or 0.0
    total = div.get("total_cash_dividend_idr") or 0.0
    if dps > 0:
        return f"Rp{dps:,.0f}/saham"
    if total > 0:
        return f"Total Rp{total / 1e12:,.2f} T"
    return "-"


def categorize_notation(code):
    if code in ("B", "M"):
        return "Kepailitan & PKPU"
    if code in ("E", "S", "D", "A"):
        return "Kondisi Keuangan & Audit"
    if code in ("L", "Y", "P"):
        return "Kepatuhan Pelaporan & Pencatatan"
    if code in ("F", "G", "V", "C", "Q"):
        return "Sanksi OJK & Hukum"
    if code in ("N", "K", "I"):
        return "Struktur Saham & Papan Ekonomi Baru"
    if code == "X":
        return "Papan Pemantauan Khusus (FCA)"
    return "Lainnya"


def build_book_style_terms(clean, ojk):
    """
    Menghimpun daftar istilah domain mentah bergaya buku (campuran kelas,
    konsep ber-garis bawah, dan contoh entitas nyata dari hasil parser).
    """
    issuers = clean.get("key_issuers", [])
    notations = clean.get("special_notations_catalog", [])
    flagged = clean.get("flagged_stocks_sample", [])
    cat1_issuers = ojk.get("category_1_sharia_issuers", [])

    sectors = sorted({i["sector_idx_ic"] for i in issuers if i.get("sector_idx_ic")})
    key_tickers = [i["ticker"] for i in issuers]
    cat1_extra = [e["ticker"] for e in cat1_issuers if e["ticker"] not in key_tickers][:3]
    flagged_codes = [f["display_code"] for f in flagged[:5]]
    highlight_notations = [f"Notasi {n['code']}" for n in notations if n["code"] in ("X", "E", "L", "Y", "F", "P", "B", "M")]

    raw_terms = [
        # Entitas & Regulator
        "Bursa Efek Indonesia",
        "Otoritas Jasa Keuangan",
        "Emiten",
        "Saham_tercatat",
        "Indeks_saham",
        "Sektor_IDX_IC",
        *sectors,
        # Papan Pencatatan & Mekanisme Perdagangan
        "Papan_pencatatan",
        "Papan Utama",
        "Papan Pengembangan",
        "Papan Akselerasi",
        "Papan Ekonomi Baru",
        "Papan Pemantauan Khusus",
        "Continuous Auction",
        "Full Call Auction",
        "Auto_rejection",
        # Notasi Khusus
        "Notasi_khusus",
        *highlight_notations,
        # Aksi Korporasi & Dividen
        "Aksi_korporasi",
        "Dividen_tunai",
        "Cum Date",
        "Ex Date",
        "Recording Date",
        "Payment Date",
        "Capital Gain",
        "Penyesuaian_harga_ex_dividend",
        # Kepatuhan Syariah & OJK DES
        "Daftar_Efek_Syariah",
        "Saham_syariah",
        "Saham_non_syariah",
        "Emiten_syariah_Kategori_I",
        "Saham_lolos_screening_Kategori_II",
        "Efek_syariah_lain",
        "Rasio_utang_berbasis_bunga",
        "Rasio_pendapatan_non_halal",
        "Kegiatan_usaha_ribawi",
        "Perjudian_maisir",
        "Ketidakpastian_gharar",
        "POJK_No_8_Tahun_2025",
        # Contoh Entitas Nyata dari Hasil Scraping & Parsing
        *key_tickers,
        *cat1_extra,
        *flagged_codes,
    ]

    # Hapus duplikat sambil menjaga urutan
    return list(dict.fromkeys(raw_terms))


def prepare_all_datasets(clean, ojk):
    rules = clean["sharia_screening_rules_ojk"]
    notations = clean["special_notations_catalog"]
    issuers = clean["key_issuers"]
    flagged = clean["flagged_stocks_sample"]
    board_samples = clean.get("listing_board_samples", [])
    cat1_issuers = ojk.get("category_1_sharia_issuers", [])
    all_sharia = ojk.get("all_sharia_tickers", [])
    sharia_set = set(all_sharia)
    cat1_map = {e["ticker"]: e["raw_line"] for e in cat1_issuers}

    # 1. Daftar Istilah Bergaya Buku (2 kolom bullet)
    book_terms = build_book_style_terms(clean, ojk)

    # 2. Profil Emiten Kunci + Jadwal Dividen
    t_emiten_hdr = ["Ticker", "Nama Emiten", "Papan", "Sektor IDX-IC", "Status DES OJK", "Usaha Utama", "Cum Date", "Ex Date", "Payment Date", "Nilai Dividen"]
    t_emiten_rows = []
    for item in issuers:
        div = item["dividends"][0] if item.get("dividends") else {}
        t_emiten_rows.append([
            item["ticker"], item["issuer_name"], item["listing_board"], item["sector_idx_ic"],
            "Syariah (DES)" if item.get("in_ojk_des") else "Non-Syariah",
            item.get("main_business_activity", "-"),
            div.get("cum_date", "-"), div.get("ex_date", "-"), div.get("payment_date", "-"), fmt_div(div),
        ])

    # 3. Katalog 18 Notasi Khusus BEI
    t_notasi_hdr = ["Kode", "Kategori Peringatan", "Arti Resmi Notasi Khusus (IDX)"]
    t_notasi_rows = [[n["code"], categorize_notation(n["code"]), n["meaning"]] for n in notations]

    # 4. Sampel Emiten Ber-Notasi Khusus + Irisan DES
    t_flagged_hdr = ["Kode Tampil", "Ticker", "Nama Emiten", "Notasi", "Pemantauan Khusus (X)", "Masuk DES OJK", "Rincian Alasan (IDX)"]
    t_flagged_rows = [
        [
            f["display_code"], f["ticker"], f["issuer_name"], ", ".join(f["notations"]),
            "Ya (FCA)" if f.get("in_watchlist_board") else "Tidak",
            "Ya" if f.get("in_ojk_des") else "Tidak",
            f["detail_reason"].replace("\n", " | "),
        ]
        for f in flagged
    ]

    # 5. Sampel Papan Pencatatan
    t_papan_hdr = ["Ticker", "Nama Emiten", "Tanggal Pencatatan", "Papan Pencatatan (IDX)", "Masuk DES OJK"]
    t_papan_rows = [
        [b["ticker"], b["issuer_name"], b["listing_date_raw"], b["listing_board"], "Ya" if b["ticker"] in sharia_set else "Tidak"]
        for b in board_samples
    ]

    # 6. Gabungan Semua Sampel Emiten IDX
    t_gabungan_hdr = ["Ticker", "Kode Tampil", "Nama Emiten", "Sumber Kelompok", "Papan", "Notasi", "FCA (X)", "Status DES OJK", "Ex Date", "Dividen"]
    t_gabungan_rows = []
    seen = set()
    for item in issuers:
        t = item["ticker"]
        seen.add(t)
        div = item["dividends"][0] if item.get("dividends") else {}
        t_gabungan_rows.append([
            t, t, item["issuer_name"], "Emiten Kunci", item["listing_board"], "-", "Tidak",
            "Syariah (DES)" if item.get("in_ojk_des") else "Non-Syariah", div.get("ex_date", "-"), fmt_div(div)
        ])
    for f in flagged:
        t = f["ticker"]
        if t in seen:
            continue
        seen.add(t)
        t_gabungan_rows.append([
            t, f["display_code"], f["issuer_name"], "Emiten Ber-Notasi",
            "Pemantauan Khusus" if f.get("in_watchlist_board") else "Reguler",
            ", ".join(f["notations"]), "Ya (FCA)" if f.get("in_watchlist_board") else "Tidak",
            "Syariah (DES)" if f.get("in_ojk_des") else "Non-Syariah", "-", "-"
        ])
    for b in board_samples:
        t = b["ticker"]
        if t in seen:
            continue
        seen.add(t)
        is_fca = "PEMANTAUAN" in b["listing_board"].upper()
        t_gabungan_rows.append([
            t, t, b["issuer_name"], "Sampel Papan", b["listing_board"].title(),
            "X" if is_fca else "-", "Ya (FCA)" if is_fca else "Tidak",
            "Syariah (DES)" if t in sharia_set else "Non-Syariah", "-", "-"
        ])

    # 7. Daftar Lengkap 656 Saham Syariah OJK DES
    t_des_hdr = ["No", "Kode Saham", "Kategori DES OJK", "Referensi Sumber"]
    t_des_rows = [
        [
            idx, t,
            "Kategori I (Sharia Issuer)" if t in cat1_map else "Kategori II (Screened Sharia)",
            cat1_map[t] if t in cat1_map else ojk.get("document_reference", "KEP-28/D.04/2025")
        ]
        for idx, t in enumerate(all_sharia, start=1)
    ]

    # 8. Kriteria POJK No. 8 Tahun 2025
    t_pojk_hdr = ["Aspek Kriteria Syariah (POJK No. 8 Tahun 2025)", "Ketentuan Resmi"]
    t_pojk_rows = [
        ["Dasar Regulasi", rules.get("regulation_reference", "POJK No. 8 Tahun 2025")],
        ["Jadwal Evaluasi DES Periodik", rules.get("des_periodic_schedule", "Mei dan November setiap tahun")],
        ["Maks. Rasio Utang Berbasis Bunga / Total Aset", f"{int(rules['max_interest_debt_to_total_assets']*100)}% (target bertahap 10 tahun: {int(rules['future_debt_ratio_target_10y']*100)}%)"],
        ["Maks. Rasio Pendapatan Non-Halal / Total Pendapatan", f"{int(rules['max_non_halal_revenue_ratio']*100)}% (pembaruan dari batas lama 10%)"],
        ["Kegiatan Usaha Terlarang", " | ".join(rules.get("prohibited_activities", []))],
    ]

    supporting_tables = {
        "Emiten_Kunci": (t_emiten_hdr, t_emiten_rows, [10, 34, 12, 22, 16, 28, 13, 13, 14, 18], [1, 3, 5, 7, 8, 9]),
        "Notasi_Khusus": (t_notasi_hdr, t_notasi_rows, [10, 32, 82], [1]),
        "Emiten_Notasi": (t_flagged_hdr, t_flagged_rows, [14, 10, 34, 12, 20, 15, 65], [1, 2, 4, 5, 6]),
        "Sampel_Papan": (t_papan_hdr, t_papan_rows, [10, 36, 18, 24, 15], [1, 3, 4, 5]),
        "Gabungan_Emiten_IDX": (t_gabungan_hdr, t_gabungan_rows, [10, 14, 34, 20, 20, 12, 14, 16, 13, 18], [1, 2, 5, 6, 7, 8, 9]),
        "Kriteria_POJK_2025": (t_pojk_hdr, t_pojk_rows, [42, 80], []),
        "DES_OJK_656_Saham": (t_des_hdr, t_des_rows, [8, 14, 30, 48], [1, 2, 3]),
    }
    return book_terms, supporting_tables


def write_book_style_excel_sheet(wb, book_terms):
    """Membuat sheet Daftar_Istilah persis format 2 kolom bullet seperti di buku."""
    ws = wb.create_sheet("Daftar_Istilah")
    black_thin = Side(style="thin", color="000000")

    # Judul di atas tabel (Row 1)
    ws.merge_cells("A1:B1")
    ws["A1"] = BOOK_TABLE_TITLE
    ws["A1"].font = Font(name="Calibri", size=11, bold=False, color="000000")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 28

    # Header 2 kolom: Daftar istilah | Daftar istilah (Row 2)
    ws["A2"] = "Daftar istilah"
    ws["B2"] = "Daftar istilah"
    for col_letter in ("A", "B"):
        c = ws[f"{col_letter}2"]
        c.font = Font(name="Calibri", size=11, bold=True, color="000000")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(left=black_thin, right=black_thin, top=black_thin, bottom=black_thin)
    ws.row_dimensions[2].height = 24

    # Bagi istilah menjadi 2 kolom seimbang
    mid = math.ceil(len(book_terms) / 2)
    left_terms = book_terms[:mid]
    right_terms = book_terms[mid:]

    for idx in range(mid):
        row_num = 3 + idx
        is_last = (idx == mid - 1)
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


def export_excel(book_terms, datasets, clean, ojk):
    os.makedirs(os.path.dirname(OUT_XLSX), exist_ok=True)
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

    # Sheet 1: Ringkasan
    ws_sum = wb.active
    ws_sum.title = "Ringkasan"
    summary_headers = ["Metrik Dataset ISMO (Tahap 3)", "Jumlah", "Keterangan"]
    summary_rows = [
        ["Total Istilah Domain (Format Buku)", len(book_terms), "Sheet Daftar_Istilah (Tabel 3.1)"],
        ["Emiten Kunci Terprofil (+Dividen)", len(clean["key_issuers"]), "Sheet Emiten_Kunci"],
        ["Katalog Notasi Khusus BEI", len(clean["special_notations_catalog"]), "Sheet Notasi_Khusus (18 kode)"],
        ["Sampel Emiten Ber-Notasi Khusus", len(clean["flagged_stocks_sample"]), "Sheet Emiten_Notasi"],
        ["Sampel Variasi Papan Pencatatan", len(clean.get("listing_board_samples", [])), "Sheet Sampel_Papan"],
        ["Total Emiten Unik Hasil Scraping IDX", len(datasets["Gabungan_Emiten_IDX"][1]), "Sheet Gabungan_Emiten_IDX"],
        ["Total Saham Syariah DES OJK", ojk.get("total_sharia_stocks", 0), ojk.get("document_reference", "KEP-28/D.04/2025")],
        ["  - Kategori I (Emiten Syariah Penuh)", ojk.get("total_category_1_sharia_issuers", 0), "BANK, BBMI, BRIS, BTPS, JMAS, PNBS, SPOT"],
        ["  - Kategori II (Lolos Screening)", ojk.get("total_category_2_screened_shares", 0), "Sheet DES_OJK_656_Saham"],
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

    for col_l, w in [("A", 40), ("B", 14), ("C", 50)]:
        ws_sum.column_dimensions[col_l].width = w
    ws_sum.freeze_panes = "A2"

    # Sheet 2: Daftar_Istilah (Format Buku 2 Kolom)
    write_book_style_excel_sheet(wb, book_terms)

    # Sheet 3..9: Semua Tabel Pendukung
    for sheet_name, (headers, rows, widths, center_cols) in datasets.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(headers)
        ws.row_dimensions[1].height = 24
        for cell in ws[1]:
            cell.fill, cell.font, cell.border = navy_fill, f_hdr, border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        center_set = set(center_cols)
        for r_idx, row_data in enumerate(rows, start=2):
            ws.append(row_data)
            rf = zebra_fill if r_idx % 2 == 1 else white_fill
            for c_idx, cell in enumerate(ws[r_idx], start=1):
                cell.fill, cell.border = rf, border
                cell.font = f_bold if c_idx == 1 else f_body
                cell.alignment = Alignment(
                    horizontal="center" if c_idx in center_set else "left",
                    vertical="center",
                    wrap_text=True,
                )

        for c_idx, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(c_idx)].width = w

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

        last_col_letter = get_column_letter(len(headers))
        rng = f"A2:{last_col_letter}{len(rows) + 1}"
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Syariah (DES)"'], fill=green_fill, font=Font(bold=True, color="166534")))
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Ya"'], fill=green_fill, font=Font(bold=True, color="166534")))
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Non-Syariah"'], fill=rose_fill, font=Font(bold=True, color="991B1B")))
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Ya (FCA)"'], fill=amber_fill, font=Font(bold=True, color="92400E")))

    wb.save(OUT_XLSX)
    print(f"[OK] Excel lengkap tersimpan di: {OUT_XLSX}")


def set_docx_cell_bg(cell, hex_color):
    cell._tc.get_or_add_tcPr().append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>'))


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
    """Border hitam tipis tegas persis gaya tabel buku ajar."""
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
    """Membuat Tabel 3.1 di Word persis seperti contoh buku (2 kolom bullet)."""
    # Judul tabel rata tengah tepat di atas tabel
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(8)
    p_cap.paragraph_format.space_after = Pt(4)
    p_cap.paragraph_format.keep_with_next = True
    r_cap = p_cap.add_run(BOOK_TABLE_TITLE)
    r_cap.font.name = "Arial"
    r_cap.font.size = Pt(10.5)
    r_cap.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

    # Tabel 2 baris x 2 kolom (Row 0 = Header, Row 1 = Daftar bullet)
    tbl = doc.add_table(rows=2, cols=2)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    set_book_table_borders(tbl)

    # Row 0: Header "Daftar istilah" | "Daftar istilah"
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

    # Row 1: Isi bullet dibagi 2 kolom seimbang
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


def export_word(book_terms, datasets, ojk):
    os.makedirs(os.path.dirname(OUT_DOCX), exist_ok=True)
    doc = Document()
    for sec in doc.sections:
        sec.page_width = Cm(21.0)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.0)
        sec.bottom_margin = Cm(2.0)
        sec.left_margin = Cm(2.0)
        sec.right_margin = Cm(2.0)

    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10)

    title = doc.add_heading("Tahap 3: Daftar Istilah & Hasil Akuisisi Data (ISMO)", level=1)
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    doc.add_paragraph(
        f"Sumber data: Bursa Efek Indonesia (idx.co.id) dan OJK Daftar Efek Syariah ({ojk.get('document_reference', 'KEP-28/D.04/2025')}) "
        f"dengan total {ojk.get('total_sharia_stocks', 0)} saham syariah terekstrak."
    )

    # Tabel Utama 3.1 — Format Persis Seperti di Buku
    add_book_style_term_table(doc, book_terms)

    # Tabel Pendukung Bukti Akuisisi Data (Tabel 3.2 - 3.6)
    section_titles = {
        "Emiten_Kunci": "Tabel 3.2 Profil Emiten Kunci, Jadwal Dividen, dan Status DES OJK",
        "Notasi_Khusus": "Tabel 3.3 Katalog 18 Notasi Khusus BEI",
        "Emiten_Notasi": "Tabel 3.4 Sampel Emiten Ber-Notasi Khusus dan Irisan DES OJK",
        "Sampel_Papan": "Tabel 3.5 Sampel Variasi Papan Pencatatan BEI",
        "Kriteria_POJK_2025": "Tabel 3.6 Kriteria Screening Syariah (POJK No. 8 Tahun 2025)",
    }

    for key, heading_text in section_titles.items():
        headers, rows, _, center_cols = datasets[key]
        doc.add_heading(heading_text, level=2)
        tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
        tbl.style = "Table Grid"
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER

        hdr_row = tbl.rows[0]
        hdr_row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
        for i, h in enumerate(headers):
            c = hdr_row.cells[i]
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
                c.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                set_docx_cell_bg(c, bg)
                p = c.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER if (c_i + 1) in center_set else WD_ALIGN_PARAGRAPH.LEFT
                run = p.add_run(str(val))
                run.font.size = Pt(8.2)
        doc.add_paragraph("")

    # Lampiran DES OJK
    des_headers, des_rows, _, _ = datasets["DES_OJK_656_Saham"]
    if INCLUDE_ALL_656_IN_WORD:
        doc.add_heading(f"Lampiran — Daftar Lengkap {len(des_rows)} Saham Syariah DES OJK", level=2)
        rows_to_write = des_rows
    else:
        doc.add_heading("Tabel 3.7 Daftar 7 Emiten Syariah Penuh (Kategori I DES OJK)", level=2)
        doc.add_paragraph(
            f"Daftar lengkap seluruh {len(des_rows)} saham syariah (Kategori I & II) tersedia pada sheet 'DES_OJK_656_Saham' di file Excel."
        )
        rows_to_write = [r for r in des_rows if "Kategori I" in r[2]]

    tbl = doc.add_table(rows=1 + len(rows_to_write), cols=len(des_headers))
    tbl.style = "Table Grid"
    hdr_row = tbl.rows[0]
    hdr_row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, h in enumerate(des_headers):
        c = hdr_row.cells[i]
        set_docx_cell_bg(c, "1E3A5F")
        run = c.paragraphs[0].add_run(str(h))
        run.bold = True
        run.font.size = Pt(8.5)
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for r_i, r_data in enumerate(rows_to_write):
        for c_i, val in enumerate(r_data):
            run = tbl.rows[r_i + 1].cells[c_i].paragraphs[0].add_run(str(val))
            run.font.size = Pt(8.2)

    doc.save(OUT_DOCX)
    print(f"[OK] Word lengkap tersimpan di : {OUT_DOCX}")


def main():
    clean = load_json(CLEAN_JSON)
    ojk = load_json(OJK_JSON)
    book_terms, datasets = prepare_all_datasets(clean, ojk)
    export_excel(book_terms, datasets, clean, ojk)
    export_word(book_terms, datasets, ojk)


if __name__ == "__main__":
    main()