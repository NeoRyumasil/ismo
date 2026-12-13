import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from playwright.sync_api import Page, sync_playwright

os.makedirs("data", exist_ok=True)

# Pemetaan nama papan BEI -> Individu OWL ISMO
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

# Pemetaan 18 kode notasi khusus BEI -> Subkelas SpecialNotation di ISMO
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

TARGET_INDICES = {
    "LQ45": "Indeks_LQ45",
    "ISSI": "Indeks_ISSI",
    "JII": "Indeks_JII",
    "COMPOSITE": "Indeks_IHSG",
    "IHSG": "Indeks_IHSG",
}

IGNORED_ENDPOINTS = {"getlivechatstatus", "footer", "header", "menu"}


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
        if mon:
            return f"{year}-{mon}-{day}T00:00:00"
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


def fetch_json_in_browser(page: Page, target_url: str) -> Optional[Any]:
    """Memanggil API IDX langsung dari konteks browser agar cookie Cloudflare otomatis terpakai."""
    try:
        return page.evaluate(
            """async (url) => {
                const resp = await fetch(url, { credentials: 'include' });
                if (!resp.ok) return null;
                return await resp.json();
            }""",
            target_url,
        )
    except Exception:
        return None


def expand_paginated_api(page: Page, api_url: str) -> Optional[Any]:
    parsed = urlparse(api_url)
    qs = parse_qs(parsed.query)
    if "length" not in qs and "pageSize" not in qs:
        return None
    if "length" in qs:
        qs["length"] = ["9999"]
    if "start" in qs:
        qs["start"] = ["0"]
    if "pageSize" in qs:
        qs["pageSize"] = ["9999"]
    if "pageNumber" in qs:
        qs["pageNumber"] = ["1"]
    full_url = urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))
    return fetch_json_in_browser(page, full_url)


def scrape_all_dom_pages(page: Page, max_pages: int = 120) -> List[List[str]]:
    """Membaca seluruh halaman tabel HTML (case-insensitive next button)."""
    all_rows: List[List[str]] = []
    seen_sigs = set()

    for _ in range(max_pages):
        rows = page.locator("table tbody tr")
        count = rows.count()
        if count == 0:
            break

        page_rows = []
        for i in range(count):
            cells = [c.inner_text().strip() for c in rows.nth(i).locator("td").all()]
            if any(cells):
                page_rows.append(cells)

        if not page_rows:
            break

        sig = tuple(tuple(r[:3]) for r in page_rows[:2])
        if sig in seen_sigs:
            break
        seen_sigs.add(sig)
        all_rows.extend(page_rows)

        next_btn = page.locator(
            "button[aria-label*='next' i]:not([disabled]), "
            "button.btn-next:not([disabled]), "
            "a.paginate_button.next:not(.disabled), "
            "li.next:not(.disabled) a"
        ).first
        if next_btn.count() == 0:
            break
        try:
            next_btn.click(timeout=3000)
            page.wait_for_timeout(1200)
        except Exception:
            break

    return all_rows


def extract_notations_from_any_json(
    node: Any,
    notations_catalog: Dict[str, Dict[str, str]],
    ensure_share_fn,
) -> None:
    """Telusuri JSON rekursif (termasuk endpoint 'content' & 'GetNotasi') untuk katalog & saham notasi."""
    if isinstance(node, list):
        for elem in node:
            extract_notations_from_any_json(elem, notations_catalog, ensure_share_fn)
    elif isinstance(node, dict):
        # Cek pasangan kode notasi + deskripsi
        code_val = node.get("Notasi") or node.get("NotationCode") or node.get("Code") or node.get("Kode")
        desc_val = node.get("Deskripsi") or node.get("Meaning") or node.get("Description") or node.get("Keterangan")
        ticker_val = node.get("KodeEmiten") or node.get("StockCode") or node.get("Emiten")

        if isinstance(code_val, str) and isinstance(desc_val, str):
            c = code_val.strip().upper()
            d = desc_val.strip()
            if c in NOTATION_CATEGORY_MAP and len(d) >= 8:
                notations_catalog[c] = {
                    "uri": f"ismo:Notasi_{c}",
                    "category": NOTATION_CATEGORY_MAP[c],
                    "notationCode": c,
                    "notationMeaning": d,
                }

        if isinstance(ticker_val, str) and re.fullmatch(r"[A-Z]{4}", ticker_val.strip().upper()):
            t = ticker_val.strip().upper()
            raw_nots = str(node.get("Notasi") or node.get("SpecialNotation") or "").upper()
            valid_codes = [ch for ch in re.findall(r"[A-Z]", raw_nots) if ch in NOTATION_CATEGORY_MAP]
            if valid_codes:
                sh = ensure_share_fn(t)
                for ch in valid_codes:
                    uri = f"ismo:Notasi_{ch}"
                    if uri not in sh["hasSpecialNotation"]:
                        sh["hasSpecialNotation"].append(uri)
                codes_str = "".join(n.split("_")[-1] for n in sorted(sh["hasSpecialNotation"]))
                sh["displayCode"] = f"{t}.{codes_str}"

        # Jika ada HTML string di dalam CMS 'content', ekstrak baris <tr><td>
        for v in node.values():
            if isinstance(v, str) and "<td" in v.lower():
                for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", v, flags=re.I | re.S):
                    tds = [
                        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", td)).strip()
                        for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.I | re.S)
                    ]
                    tds = [x for x in tds if x]
                    if len(tds) >= 2 and tds[0].upper() in NOTATION_CATEGORY_MAP:
                        c = tds[0].upper()
                        notations_catalog[c] = {
                            "uri": f"ismo:Notasi_{c}",
                            "category": NOTATION_CATEGORY_MAP[c],
                            "notationCode": c,
                            "notationMeaning": tds[1],
                        }
            elif isinstance(v, (dict, list)):
                extract_notations_from_any_json(v, notations_catalog, ensure_share_fn)


def build_normalized_ontology_data(
    captured_api: List[Dict[str, Any]],
    dom_fallback: Dict[str, Any],
) -> Dict[str, Any]:
    shares: Dict[str, Dict[str, Any]] = {}
    notations_catalog: Dict[str, Dict[str, str]] = {}

    def ensure_share(ticker: str) -> Dict[str, Any]:
        t = ticker.strip().upper()
        if t not in shares:
            shares[t] = {
                "share_uri": f"ismo:{t}_Share",
                "issuer_uri": f"ismo:PT_{t}",
                "tickerSymbol": t,
                "displayCode": t,
                "issuerName": None,
                "listingDate": None,
                "listedOnBoard": None,
                "tradedWithMechanism": None,
                "hasSpecialNotation": [],
                "includedInIndex": [],
                "referencePrice": None,
            }
        return shares[t]

    # 1. Ekstrak dari seluruh API JSON yang tertangkap
    for item in captured_api:
        endpoint = item["endpoint"].lower()
        source_tag = item.get("source_page", "").lower()
        url = item["url"]
        payload = item["data"]

        if source_tag == "notasi_khusus" or "notasi" in endpoint or "notation" in endpoint or endpoint == "content":
            extract_notations_from_any_json(payload, notations_catalog, ensure_share)

        rows = []
        if isinstance(payload, dict):
            rows = payload.get("data") or payload.get("Results") or payload.get("replies") or []
        elif isinstance(payload, list):
            rows = payload

        if not isinstance(rows, list):
            continue

        # A. Daftar Saham (GetSecuritiesStock / GetStockList)
        if any(k in endpoint for k in ["securitiesstock", "stocklist", "getstock"]):
            for r in rows:
                if not isinstance(r, dict):
                    continue
                ticker = (r.get("Code") or r.get("KodeEmiten") or r.get("StockCode") or "").strip().upper()
                if not re.fullmatch(r"[A-Z]{4}", ticker):
                    continue
                sh = ensure_share(ticker)
                name_val = r.get("Name") or r.get("NamaEmiten") or r.get("StockName")
                if name_val:
                    sh["issuerName"] = str(name_val).strip()
                ldate = r.get("ListingDate") or r.get("TanggalPencatatan")
                if ldate:
                    sh["listingDate"] = normalize_date_iso(str(ldate))
                board = normalize_board(str(r.get("ListingBoard") or r.get("PapanPencatatan") or ""))
                if board:
                    sh["listedOnBoard"] = board

        # B. Ringkasan Saham -> referencePrice + StockName cadangan
        if "stocksummary" in endpoint:
            for r in rows:
                if not isinstance(r, dict):
                    continue
                ticker = (r.get("StockCode") or r.get("Code") or "").strip().upper()
                if not re.fullmatch(r"[A-Z]{4}", ticker):
                    continue
                sh = ensure_share(ticker)
                if not sh["issuerName"] and r.get("StockName"):
                    sh["issuerName"] = str(r["StockName"]).strip()
                close_p = parse_number(r.get("Close") or r.get("Previous") or r.get("LastPrice"))
                if close_p and close_p > 0:
                    sh["referencePrice"] = close_p

        # C. Konstituen Indeks (LQ45, ISSI, JII, IHSG)
        if "index" in endpoint or "indeks" in endpoint or "constituent" in endpoint:
            idx_uri = None
            for idx_key, mapped_uri in TARGET_INDICES.items():
                if idx_key.lower() in url.lower():
                    idx_uri = mapped_uri
                    break
            if idx_uri:
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    ticker = (r.get("Code") or r.get("StockCode") or r.get("KodeEmiten") or "").strip().upper()
                    if re.fullmatch(r"[A-Z]{4}", ticker):
                        sh = ensure_share(ticker)
                        if idx_uri not in sh["includedInIndex"]:
                            sh["includedInIndex"].append(idx_uri)

    # 2. Lengkapi dari DOM Fallback
    for page_name, pdata in dom_fallback.items():
        for row in pdata.get("table_rows", []):
            if page_name == "notasi_khusus" and len(row) >= 2:
                c0 = row[0].strip().upper()
                if c0 in NOTATION_CATEGORY_MAP:
                    notations_catalog.setdefault(
                        c0,
                        {
                            "uri": f"ismo:Notasi_{c0}",
                            "category": NOTATION_CATEGORY_MAP[c0],
                            "notationCode": c0,
                            "notationMeaning": row[1].strip(),
                        },
                    )
                for idx_c, cell in enumerate(row):
                    m_tick = re.match(r"^([A-Z]{4})(?:\.([A-Z]+))?$", cell.strip().upper())
                    if m_tick:
                        t, suffix = m_tick.group(1), m_tick.group(2)
                        sh = ensure_share(t)
                        # Cek kolom berikutnya untuk kode notasi terpisah (misal "X" atau "E, X")
                        extra_codes = list(suffix) if suffix else []
                        for nxt in row[idx_c + 1 :]:
                            if len(nxt.strip()) <= 15:
                                extra_codes.extend(
                                    ch for ch in re.findall(r"[A-Z]", nxt.upper()) if ch in NOTATION_CATEGORY_MAP
                                )
                        for ch in extra_codes:
                            not_uri = f"ismo:Notasi_{ch}"
                            if not_uri not in sh["hasSpecialNotation"]:
                                sh["hasSpecialNotation"].append(not_uri)
                        if sh["hasSpecialNotation"]:
                            codes_str = "".join(n.split("_")[-1] for n in sorted(sh["hasSpecialNotation"]))
                            sh["displayCode"] = f"{t}.{codes_str}"
                        break

            elif page_name == "daftar_saham" and len(row) >= 3:
                for i, cell in enumerate(row):
                    if re.fullmatch(r"[A-Z]{4}", cell.strip()):
                        sh = ensure_share(cell.strip())
                        if i + 1 < len(row) and not sh["issuerName"]:
                            sh["issuerName"] = row[i + 1].strip()
                        for other in row[i + 2 :]:
                            b = normalize_board(other)
                            if b and not sh["listedOnBoard"]:
                                sh["listedOnBoard"] = b
                            dt = normalize_date_iso(other)
                            if dt and not sh["listingDate"]:
                                sh["listingDate"] = dt
                        break

    # 3. Selaraskan papan & mekanisme perdagangan sesuai aturan SWRL ISMO
    for sh in shares.values():
        if "ismo:Notasi_X" in sh["hasSpecialNotation"] and not sh["listedOnBoard"]:
            sh["listedOnBoard"] = "Papan_Pemantauan_Khusus"
        if sh["listedOnBoard"] == "Papan_Pemantauan_Khusus":
            sh["tradedWithMechanism"] = "Mekanisme_Full_Call_Auction"
        elif sh["listedOnBoard"]:
            sh["tradedWithMechanism"] = "Mekanisme_Continuous_Auction"

    with_board = sum(1 for s in shares.values() if s["listedOnBoard"])
    with_price = sum(1 for s in shares.values() if s["referencePrice"] is not None)
    with_notasi = sum(1 for s in shares.values() if s["hasSpecialNotation"])

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "summary": {
            "total_shares": len(shares),
            "shares_with_board": with_board,
            "shares_with_reference_price": with_price,
            "shares_with_special_notation": with_notasi,
            "total_notations_catalog": len(notations_catalog),
        },
        "notations_catalog": sorted(notations_catalog.values(), key=lambda x: x["notationCode"]),
        "shares": sorted(shares.values(), key=lambda x: x["tickerSymbol"]),
    }


def scrape_idx_stealth() -> None:
    captured_api: List[Dict[str, Any]] = []
    captured_urls = set()
    dom_fallback: Dict[str, Any] = {}
    active_page_name = {"value": "home"}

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
            if "idx.co.id/primary/" in url and response.status == 200:
                if "application/json" in response.headers.get("content-type", ""):
                    endpoint = url.split("?")[0].split("/")[-1]
                    if endpoint.lower() in IGNORED_ENDPOINTS or url in captured_urls:
                        return
                    try:
                        data = response.json()
                        captured_urls.add(url)
                        captured_api.append({
                            "source_page": active_page_name["value"],
                            "endpoint": endpoint,
                            "url": url,
                            "data": data,
                        })
                        print(f"[API CAPTURED] ({active_page_name['value']}) {endpoint}")
                    except Exception:
                        pass

        page.on("response", handle_response)

        print("Membuka beranda IDX...")
        page.goto("https://www.idx.co.id/id", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        pages = {
            "notasi_khusus": "https://www.idx.co.id/id/perusahaan-tercatat/notasi-khusus/",
            "daftar_saham": "https://www.idx.co.id/id/data-pasar/data-saham/daftar-saham/",
            "ringkasan_saham": "https://www.idx.co.id/id/data-pasar/ringkasan-perdagangan/ringkasan-saham/",
            "indeks_saham": "https://www.idx.co.id/id/data-pasar/data-saham/indeks-saham/",
        }

        for name, url in pages.items():
            active_page_name["value"] = name
            print(f"--> Membuka {name}...")
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)

            for item in list(captured_api):
                if item.get("_expanded"):
                    continue
                item["_expanded"] = True
                full_json = expand_paginated_api(page, item["url"])
                if full_json and isinstance(full_json, dict):
                    item["data"] = full_json
                    print(f"    [FULL API EXPANDED] {item['endpoint']}")

            # Panggil langsung API daftar saham & notasi BEI menggunakan cookies sesi aktif
            if name == "daftar_saham":
                direct_stock_url = (
                    "https://www.idx.co.id/primary/StockData/GetSecuritiesStock"
                    "?start=0&length=9999&code=&sector=&board=&language=id-id"
                )
                direct_data = fetch_json_in_browser(page, direct_stock_url)
                if direct_data and isinstance(direct_data, dict):
                    captured_api.append({
                        "source_page": "daftar_saham_direct",
                        "endpoint": "GetSecuritiesStock",
                        "url": direct_stock_url,
                        "data": direct_data,
                        "_expanded": True,
                    })
                    print(f"    [DIRECT API OK] GetSecuritiesStock ({len(direct_data.get('data', []))} baris)")

            elif name == "notasi_khusus":
                direct_notasi_url = (
                    "https://www.idx.co.id/primary/ListedCompany/GetNotasi"
                    "?start=0&length=9999&language=id-id"
                )
                notasi_data = fetch_json_in_browser(page, direct_notasi_url)
                if notasi_data and isinstance(notasi_data, dict):
                    captured_api.append({
                        "source_page": "notasi_khusus_direct",
                        "endpoint": "GetNotasi",
                        "url": direct_notasi_url,
                        "data": notasi_data,
                        "_expanded": True,
                    })
                    print(f"    [DIRECT API OK] GetNotasi")

            # Baca DOM jika endpoint JSON belum mengembalikan baris penuh
            max_p = 15 if name == "notasi_khusus" else 5
            table_data = scrape_all_dom_pages(page, max_pages=max_p)
            dom_fallback[name] = {
                "url": url,
                "title": page.title(),
                "table_rows": table_data,
            }
            print(f"    Title: {page.title()} | DOM Rows: {len(table_data)}")

        context.close()

    with open("data/idx_api_raw.json", "w", encoding="utf-8") as f:
        json.dump(captured_api, f, indent=2, ensure_ascii=False)
    with open("data/idx_dom_raw.json", "w", encoding="utf-8") as f:
        json.dump(dom_fallback, f, indent=2, ensure_ascii=False)

    normalized = build_normalized_ontology_data(captured_api, dom_fallback)
    with open("data/ismo_market_normalized.json", "w", encoding="utf-8") as f:
        json.dump(normalized, f, indent=2, ensure_ascii=False)

    s = normalized["summary"]
    print(
        f"\nSelesai! {s['total_shares']} saham | Papan: {s['shares_with_board']} | "
        f"RefPrice: {s['shares_with_reference_price']} | Notasi Khusus: {s['shares_with_special_notation']} "
        f"(Katalog: {s['total_notations_catalog']})"
    )


if __name__ == "__main__":
    scrape_idx_stealth()