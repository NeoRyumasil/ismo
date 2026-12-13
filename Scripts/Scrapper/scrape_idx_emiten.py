import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from playwright.sync_api import sync_playwright

os.makedirs("data", exist_ok=True)

DEFAULT_TICKERS = [
    "BBRI", "BBCA", "BMRI", "BRIS", "BTPS", "BANK",
    "TLKM", "ASII", "ICBP", "SMGR", "ACST", "LAPD", "MTPS", "ARTI",
]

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


def load_target_tickers(max_auto: int = 30) -> List[str]:
    """Gabungkan ticker prioritas dengan saham notasi khusus & LQ45/JII dari hasil scrape_idx.py."""
    tickers = list(DEFAULT_TICKERS)
    market_file = "data/ismo_market_normalized.json"
    if os.path.exists(market_file):
        with open(market_file, "r", encoding="utf-8") as f:
            market = json.load(f)
        for sh in market.get("shares", []):
            t = sh.get("tickerSymbol")
            if not t or t in tickers:
                continue
            if sh.get("hasSpecialNotation") or "Indeks_LQ45" in sh.get("includedInIndex", []) or "Indeks_JII" in sh.get("includedInIndex", []):
                tickers.append(t)
                if len(tickers) >= max_auto:
                    break
    return tickers


def normalize_sector_uri(raw_sector: str) -> Optional[str]:
    if not raw_sector:
        return None
    cleaned = re.sub(r"[^A-Za-z0-9\s]", " ", raw_sector).strip()
    if not cleaned:
        return None
    words = [w.capitalize() for w in cleaned.split()]
    if words[0].lower() != "sektor":
        words.insert(0, "Sektor")
    return "ismo:" + "_".join(words)


def normalize_board(raw_board: str) -> Optional[str]:
    low = (raw_board or "").strip().lower()
    for key, val in BOARD_MAP.items():
        if key in low:
            return val
    return None


def normalize_date_iso(raw_date: str) -> Optional[str]:
    if not raw_date:
        return None
    txt = str(raw_date).strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}T", txt):
        return txt[:19]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", txt):
        return f"{txt}T00:00:00"
    try:
        dt = datetime.fromisoformat(txt.replace("Z", ""))
        return dt.strftime("%Y-%m-%dT00:00:00")
    except Exception:
        return None


def parse_number(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = re.sub(r"[^\d.,-]", "", str(val)).strip()
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        parts = cleaned.split(",")
        cleaned = cleaned.replace(",", "") if len(parts[-1]) == 3 else cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def classify_issuer_activity(issuer_name: str, sector_uri: Optional[str], main_business: str) -> Dict[str, str]:
    """Menentukan tipe emiten & aktivitas usaha untuk klasifikasi Syariah/Konvensional ISMO."""
    text = f"{issuer_name} {main_business}".lower()
    is_bank = "bank" in text or (sector_uri == "ismo:Sektor_Keuangan" and ("perbankan" in text or "banking" in text))

    if is_bank:
        if "syariah" in text or "sharia" in text:
            return {
                "issuer_type": "ismo:ShariaIssuer",
                "business_activity": "ismo:Usaha_Halal_Umum",
            }
        return {
            "issuer_type": "ismo:ConventionalIssuer",
            "business_activity": "ismo:Usaha_Perbankan_Konvensional",
        }

    return {
        "issuer_type": "ismo:ConventionalIssuer",
        "business_activity": "ismo:Usaha_Halal_Umum",
    }


def extract_emiten_ontology_record(
    ticker: str,
    api_entries: List[Dict[str, Any]],
    dom_fields: List[str],
) -> Dict[str, Any]:
    issuer_name = f"PT {ticker} Tbk"
    sector_uri: Optional[str] = None
    board_uri: Optional[str] = None
    listing_date: Optional[str] = None
    main_business = ""
    dividends: List[Dict[str, Any]] = []
    other_actions: List[Dict[str, Any]] = []

    for entry in api_entries:
        url = entry["url"].lower()
        data = entry["data"]
        if not isinstance(data, dict):
            continue

        # 1. Detail Profil Emiten (GetCompanyProfilesDetail)
        if "companyprofilesdetail" in url:
            profiles = data.get("Profiles") or []
            if profiles and isinstance(profiles, list):
                prof = profiles[0]
                if prof.get("NamaEmiten"):
                    issuer_name = prof["NamaEmiten"].strip()
                if prof.get("Sektor"):
                    sector_uri = normalize_sector_uri(prof["Sektor"])
                if prof.get("PapanPencatatan"):
                    board_uri = normalize_board(prof["PapanPencatatan"])
                if prof.get("TanggalPencatatan"):
                    listing_date = normalize_date_iso(prof["TanggalPencatatan"])
                if prof.get("KegiatanUsahaUtama"):
                    main_business = prof["KegiatanUsahaUtama"].strip()

            # Dividen di dalam payload CompanyProfilesDetail
            raw_divs = data.get("Dividen") or data.get("Dividends") or []
            for idx, d in enumerate(raw_divs, start=1):
                note = str(d.get("Nama") or d.get("Note") or d.get("Jenis") or "").strip()
                is_interim = "interim" in note.lower()
                div_class = "ismo:InterimCashDividend" if is_interim else "ismo:CashDividend"
                div_uri = f"ismo:Dividen_{'Interim_' if is_interim else ''}{ticker}_{idx}"

                cum_dt = normalize_date_iso(d.get("CumDate") or d.get("TanggalCum") or "")
                ex_dt = normalize_date_iso(d.get("ExDate") or d.get("TanggalEx") or "")
                rec_dt = normalize_date_iso(d.get("RecordingDate") or d.get("TanggalPencatatan") or "")
                pay_dt = normalize_date_iso(d.get("PaymentDate") or d.get("TanggalPembayaran") or "")
                dps = parse_number(d.get("DividenPerSaham") or d.get("CashDividend") or d.get("Value"))
                total_div = parse_number(d.get("TotalDividen") or d.get("TotalCashDividend"))

                if cum_dt or ex_dt or pay_dt:
                    dividends.append({
                        "uri": div_uri,
                        "rdf_type": div_class,
                        "triggersPriceEffect": "ismo:Efek_Penyesuaian_ExDividend",
                        "cumDate": cum_dt,
                        "exDate": ex_dt,
                        "recordingDate": rec_dt,
                        "paymentDate": pay_dt,
                        "dividendPerShareIDR": dps,
                        "totalCashDividendIDR": total_div,
                        "note": note,
                    })

            # Aksi korporasi lain (Stock Split / Rights Issue) di IssuedHistory
            history = data.get("IssuedHistory") or []
            for idx, h in enumerate(history, start=1):
                jenis = str(h.get("JenisTindakan") or h.get("ActionType") or "").strip()
                low_j = jenis.lower()
                if "split" in low_j or "pemecahan" in low_j:
                    other_actions.append({
                        "uri": f"ismo:StockSplit_{ticker}_{idx}",
                        "rdf_type": "ismo:StockSplitAction",
                        "comment": jenis,
                        "date": normalize_date_iso(h.get("TanggalPencatatan") or ""),
                    })
                elif "hmetd" in low_j or "rights" in low_j or "terbatas" in low_j:
                    other_actions.append({
                        "uri": f"ismo:RightsIssue_{ticker}_{idx}",
                        "rdf_type": "ismo:RightsIssueAction",
                        "comment": jenis,
                        "date": normalize_date_iso(h.get("TanggalPencatatan") or ""),
                    })

    # Fallback ekstraksi DOM jika API tidak mengembalikan nama/papan/sektor
    for i, line in enumerate(dom_fields):
        low = line.lower()
        if low == "papan pencatatan" and i + 1 < len(dom_fields) and not board_uri:
            board_uri = normalize_board(dom_fields[i + 1])
        elif low == "sektor" and i + 1 < len(dom_fields) and not sector_uri:
            sector_uri = normalize_sector_uri(dom_fields[i + 1])
        elif low == "tanggal pencatatan" and i + 1 < len(dom_fields) and not listing_date:
            listing_date = normalize_date_iso(dom_fields[i + 1])

    classification = classify_issuer_activity(issuer_name, sector_uri, main_business)

    return {
        "ticker": ticker,
        "issuer": {
            "uri": f"ismo:PT_{ticker}",
            "rdf_type": classification["issuer_type"],
            "issuerName": issuer_name,
            "belongsToSector": sector_uri,
            "conductsBusinessActivity": classification["business_activity"],
            "issuesShare": f"ismo:{ticker}_Share",
            "mainBusinessSummary": main_business,
        },
        "share": {
            "uri": f"ismo:{ticker}_Share",
            "tickerSymbol": ticker,
            "displayCode": ticker,
            "issuedBy": f"ismo:PT_{ticker}",
            "listedOnBoard": board_uri,
            "listingDate": listing_date,
            "hasCorporateAction": [d["uri"] for d in dividends] + [a["uri"] for a in other_actions],
        },
        "corporate_actions": {
            "dividends": dividends,
            "other_actions": other_actions,
        },
    }


def scrape_emiten_profiles() -> None:
    tickers = load_target_tickers(max_auto=30)
    print(f"Target emiten ({len(tickers)}): {tickers}")

    profiles_dom: Dict[str, Any] = {}
    captured_by_ticker: Dict[str, List[Dict[str, Any]]] = {t: [] for t in tickers}
    current_ticker = {"value": ""}

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir="./tmp_profile",
            channel="chrome",
            headless=False,
            viewport={"width": 1366, "height": 800},
            ignore_default_args=["--enable-automation"],
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0]
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        def handle_response(response):
            url = response.url
            t = current_ticker["value"]
            if not t:
                return
            if "idx.co.id" in url and response.status == 200:
                if "application/json" in response.headers.get("content-type", ""):
                    if any(
                        k in url
                        for k in [
                            "GetCompanyProfilesDetail",
                            "GetAnnouncement",
                            "GetDividend",
                            "GetCorporateAction",
                            "GetStockList",
                        ]
                    ):
                        try:
                            key = url.split("?")[0].split("/")[-1]
                            captured_by_ticker[t].append(
                                {"endpoint": key, "url": url, "data": response.json()}
                            )
                            print(f"    [DETAIL API CAPTURED] {t} -> {key}")
                        except Exception:
                            pass

        page.on("response", handle_response)

        # Buka beranda dulu agar sesi Cloudflare valid
        page.goto("https://www.idx.co.id/id", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)

        for t in tickers:
            current_ticker["value"] = t
            url = f"https://www.idx.co.id/id/perusahaan-tercatat/profil-perusahaan-tercatat/{t}"
            print(f"--> Mengambil profil {t}...")
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)

            text_lines = [
                el.inner_text().strip()
                for el in page.locator("main td, main dd, main p, main span").all()
                if 2 <= len(el.inner_text().strip()) <= 250
            ]
            profiles_dom[t] = {
                "url": url,
                "title": page.title(),
                "extracted_fields": text_lines[:80],
            }
            print(f"    {t} selesai | Fields DOM: {len(text_lines)} | APIs: {len(captured_by_ticker[t])}")

        context.close()

    with open("data/idx_emiten_profiles.json", "w", encoding="utf-8") as f:
        json.dump(profiles_dom, f, indent=2, ensure_ascii=False)
    with open("data/idx_emiten_detail_apis.json", "w", encoding="utf-8") as f:
        json.dump(captured_by_ticker, f, indent=2, ensure_ascii=False)

    normalized_emiten = [
        extract_emiten_ontology_record(
            t,
            captured_by_ticker.get(t, []),
            profiles_dom.get(t, {}).get("extracted_fields", []),
        )
        for t in tickers
    ]
    with open("data/ismo_emiten_normalized.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "total_emiten": len(normalized_emiten),
                "emiten": normalized_emiten,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )

    print("\n=== SELESAI SCRAPE PROFIL EMITEN -> data/ismo_emiten_normalized.json ===")


if __name__ == "__main__":
    scrape_emiten_profiles()