import json
import os

def load_json(path):
    if not os.path.exists(path):
        print(f"[SKIP] File belum ditemukan: {path}")
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def to_xsd_date(iso_str):
    """Potong '2026-04-20T00:00:00' menjadi '2026-04-20' agar valid untuk OWL xsd:date."""
    if not iso_str or iso_str.startswith("1900") or iso_str.startswith("1911"):
        return None
    return iso_str[:10]

def build_clean_dataset():
    dom_raw = load_json("data/idx_dom_raw.json") or {}
    emiten_api = load_json("data/idx_emiten_detail_apis.json") or {}
    concepts_raw = load_json("data/idx_concepts_raw.json") or {}
    ojk_des = load_json("data/ojk_des_parsed.json") or {}

    sharia_ticker_set = set(ojk_des.get("all_sharia_tickers", []))

    # 1. Pisahkan 18 Definisi Notasi Khusus vs 10 Emiten Ber-Notasi dari idx_dom_raw.json
    special_notations = []
    flagged_stocks = []

    for row in dom_raw.get("notasi_khusus", {}).get("table_rows_sample", []):
        if len(row) == 2:
            special_notations.append({
                "code": row[0].strip(),
                "meaning": row[1].strip()
            })
        elif len(row) >= 4:
            base_ticker = row[0].split(".")[0].strip()
            codes = [c.strip() for c in row[2].split(",") if c.strip()]
            flagged_stocks.append({
                "ticker": base_ticker,
                "display_code": row[0].strip(),
                "issuer_name": row[1].strip(),
                "notations": codes,
                "detail_reason": row[3].strip(),
                "in_watchlist_board": "X" in codes,
                "in_ojk_des": (base_ticker in sharia_ticker_set) if sharia_ticker_set else None
            })

    # 2. Ambil sampel Papan Pencatatan dari tabel Daftar Saham (buat bukti variasi board)
    board_samples = []
    for row in dom_raw.get("daftar_saham", {}).get("table_rows_sample", []):
        if len(row) >= 5:
            board_samples.append({
                "ticker": row[0].strip(),
                "issuer_name": row[1].strip(),
                "listing_date_raw": row[2].strip(),
                "listing_board": row[4].strip()
            })

    # 3. Bersihkan 7 Profil Emiten Kunci + Jadwal Dividen (buang Direktur, Obligasi, dll.)
    key_issuers = []
    for _, entry in emiten_api.items():
        data = entry.get("data", {})
        profiles = data.get("Profiles", [])
        if not profiles:
            continue
        p = profiles[0]
        ticker = p.get("KodeEmiten", "").strip()

        dividends = []
        for d in data.get("Dividen", []):
            dividends.append({
                "fiscal_year": d.get("TahunBuku"),
                "type_code": d.get("Jenis"),  # dt = dividen tunai, dti = dividen tunai interim
                "dividend_per_share_idr": d.get("CashDividenPerSaham", 0.0),
                "total_cash_dividend_idr": d.get("CashDividenTotal", 0.0),
                "cum_date": to_xsd_date(d.get("TanggalCum")),
                "ex_date": to_xsd_date(d.get("TanggalExRegulerDanNegosiasi")),
                "recording_date": to_xsd_date(d.get("TanggalDPS")),
                "payment_date": to_xsd_date(d.get("TanggalPembayaran")),
            })

        key_issuers.append({
            "ticker": ticker,
            "issuer_name": p.get("NamaEmiten", "").strip(),
            "listing_board": p.get("PapanPencatatan", "").strip(),
            "sector_idx_ic": p.get("Sektor", "").strip(),
            "subsector": p.get("SubSektor", "").strip(),
            "industry": p.get("Industri", "").strip(),
            "main_business_activity": p.get("KegiatanUsahaUtama", "").strip(),
            "listing_date": to_xsd_date(p.get("TanggalPencatatan")),
            "in_ojk_des": (ticker in sharia_ticker_set) if sharia_ticker_set else None,
            "dividends": dividends
        })

    # 4. Ekstrak aturan POJK Syariah & sektor IDX-IC dari idx_concepts_raw.json
    syariah_snippets = concepts_raw.get("idx_syariah", {}).get("snippets", [])
    sharia_screening_rules = {
        "regulation_reference": "POJK No. 8 Tahun 2025",
        "des_periodic_schedule": "Mei dan November setiap tahun",
        "max_interest_debt_to_total_assets": 0.45,
        "future_debt_ratio_target_10y": 0.33,
        "max_non_halal_revenue_ratio": 0.05,
        "prohibited_activities": [
            s for s in syariah_snippets
            if any(k in s.lower() for k in ["perjudian", "ribawi", "gharar", "haram", "mudarat", "bertentangan"])
        ][:8]
    }

    clean_output = {
        "metadata": {
            "ontology_name": "ISMO (Indonesian Stock Market Ontology)",
            "total_special_notations": len(special_notations),
            "total_key_issuers": len(key_issuers),
            "total_flagged_stocks": len(flagged_stocks),
            "ojk_des_loaded": bool(sharia_ticker_set)
        },
        "special_notations_catalog": special_notations,
        "sharia_screening_rules_ojk": sharia_screening_rules,
        "key_issuers": key_issuers,
        "flagged_stocks_sample": flagged_stocks,
        "listing_board_samples": board_samples
    }

    with open("data/ismo_clean_dataset.json", "w", encoding="utf-8") as f:
        json.dump(clean_output, f, indent=2, ensure_ascii=False)

    print("=== SELESAI PARSING & KONSOLIDASI DATA ISMO ===")
    print(f"Katalog Notasi Khusus  : {len(special_notations)} kode")
    print(f"Emiten Kunci (+Dividen): {[i['ticker'] for i in key_issuers]}")
    print(f"Emiten Ber-Notasi      : {[s['display_code'] for s in flagged_stocks]}")
    print(f"Status OJK DES terhubung: {bool(sharia_ticker_set)}")
    print("Output bersih tersimpan di: data/ismo_clean_dataset.json")

if __name__ == "__main__":
    build_clean_dataset()