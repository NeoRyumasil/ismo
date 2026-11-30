import json
import os
import re
import pdfplumber

PDF_PATH = "data/DES_OJK.pdf"
OUTPUT_PATH = "data/ojk_des_parsed.json"

# Normalisasi huruf Yunani/Sirilik hasil OCR dokumen resmi ke Latin ASCII
HOMOGLYPH_MAP = str.maketrans({
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I",
    "Κ": "K", "Μ": "M", "Ν": "N", "Ο": "O", "Ρ": "P", "Τ": "T",
    "Υ": "Y", "Χ": "X", "С": "C", "А": "A", "В": "B", "Е": "E",
    "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "Т": "T"
})

STOPWORDS = {
    "YANG", "DARI", "PADA", "ATAU", "EFEK", "BIRO", "BANK", "DANA",
    "JASA", "KOTA", "DESA", "ATAS", "OLEH", "KODE", "NAMA", "PTBK",
    "LAIN", "SAMA", "REAL", "GOLF", "LAND", "FOOD", "MILL", "PACK",
    "ASIA", "INDO", "JAYA", "DUA.", "SARI", "TIGA", "SATU", "MAJU"
}

KEY_STOCKS = ["BRIS", "TLKM", "ICBP", "ASII", "JMAS", "SMGR", "SCNP", "ACST", "BBRI", "BBCA", "BMRI"]

def normalize_text(text):
    return text.translate(HOMOGLYPH_MAP)

def parse_ojk_des(pdf_path=PDF_PATH):
    if not os.path.exists(pdf_path):
        print(f"[ERROR] File '{pdf_path}' belum ditemukan.")
        return

    category_1_sharia_issuers = []
    category_2_screened_shares = []
    seen_tickers = set()
    current_category = "I"

    with pdfplumber.open(pdf_path) as pdf:
        print(f"Membaca PDF DES OJK ({len(pdf.pages)} halaman)...")

        for idx, page in enumerate(pdf.pages):
            raw_text = normalize_text(page.extract_text() or "")
            lines = raw_text.splitlines()

            for line in lines:
                if "II. Saham" in line or "A. Energi" in line:
                    current_category = "II"
                elif "III. Efek Syariah Lain" in line:
                    current_category = "III"

                # Cari pola nomor urut + kode saham 4 huruf kapital (mengakomodasi baris tabel yang rapi maupun sedikit bergeser)
                if current_category in ("I", "II"):
                    # Ambil semua token 4 huruf kapital murni di baris yang diawali angka atau mengandung "PT "
                    if re.search(r"^\d+\s+", line.strip()) or "PT " in line:
                        tokens = re.findall(r"\b([A-Z]{4})\b", line)
                        # Khusus BANK (PT Bank Aladin Syariah Tbk) di Kategori I, izinkan ticker "BANK"
                        for t in tokens:
                            if t == "BANK" and "Aladin" in line:
                                pass
                            elif t in STOPWORDS:
                                continue
                            if t not in seen_tickers:
                                seen_tickers.add(t)
                                entry = {
                                    "ticker": t,
                                    "category": "ShariaIssuerShare (Cat I)" if current_category == "I" else "ScreenedShariaShare (Cat II)",
                                    "raw_line": line.strip(),
                                    "page": idx + 1
                                }
                                if current_category == "I":
                                    category_1_sharia_issuers.append(entry)
                                else:
                                    category_2_screened_shares.append(entry)
                                break  # 1 ticker per baris (kecuali baris gabungan; sudah cukup bersih)

    verification = {ticker: (ticker in seen_tickers) for ticker in KEY_STOCKS}

    result = {
        "document_reference": "KEP-28/D.04/2025 (DES Periode I 2025, ditetapkan 22 Mei 2025)",
        "source_file": pdf_path,
        "total_sharia_stocks": len(seen_tickers),
        "total_category_1_sharia_issuers": len(category_1_sharia_issuers),
        "total_category_2_screened_shares": len(category_2_screened_shares),
        "key_stocks_des_verification": verification,
        "category_1_sharia_issuers": category_1_sharia_issuers,
        "sample_category_2_entries": category_2_screened_shares[:25],
        "all_sharia_tickers": sorted(list(seen_tickers)),
    }

    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)

    print("\n=== SELESAI PARSING OJK DES (KEP-28/D.04/2025) ===")
    print(f"Total saham syariah terekstrak : {len(seen_tickers)}")
    print(f"Kategori I (Emiten Syariah)    : {[e['ticker'] for e in category_1_sharia_issuers]}")
    print(f"Verifikasi saham kunci         : {verification}")
    print(f"File tersimpan di              : {OUTPUT_PATH}")

if __name__ == "__main__":
    parse_ojk_des()