import json
import os
from playwright.sync_api import sync_playwright

os.makedirs("data", exist_ok=True)

TARGET_TICKERS = ["BBRI", "BBCA", "BMRI", "BRIS", "TLKM", "ASII", "ICBP", "UNVR"]

def scrape_targeted():
    captured_api = {}
    stock_profiles = {}
    edu_concepts = {}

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

        # Tangkap SEMUA respons JSON dari idx.co.id (kecuali widget chat & footer)
        def handle_response(response):
            url = response.url
            if "idx.co.id" in url and response.status == 200:
                if "application/json" in response.headers.get("content-type", ""):
                    if not any(skip in url for skip in ["GetLiveChatStatus", "Footer", "/content"]):
                        try:
                            name = url.split("?")[0].split("/")[-1]
                            captured_api[name] = {"url": url, "data": response.json()}
                            print(f"[API DATA CAPTURED] {name}")
                        except Exception:
                            pass

        page.on("response", handle_response)

        # 1. Buka Daftar Saham & cari ticker target satu per satu di kotak pencarian
        print("--> Membuka Daftar Saham untuk mengambil ticker kunci...")
        page.goto("https://www.idx.co.id/id/data-pasar/data-saham/daftar-saham/", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)

        search_input = page.locator("input[type='search'], input[placeholder*='Cari'], input[placeholder*='Kode']").first

        for ticker in TARGET_TICKERS:
            try:
                search_input.fill("")
                search_input.fill(ticker)
                page.wait_for_timeout(2500)

                rows = page.locator("table tbody tr")
                matched = []
                for i in range(rows.count()):
                    cells = [c.inner_text().strip() for c in rows.nth(i).locator("td").all()]
                    if any(ticker == c.upper() for c in cells):
                        matched.append(cells)

                stock_profiles[ticker] = matched
                print(f"    {ticker}: {matched[0] if matched else 'Tidak ditemukan di DOM'}")
            except Exception as e:
                print(f"    [WARN] Gagal cari {ticker}: {e}")

        # 2. Ambil teks konsep resmi Saham & IDX Syariah (pengganti Glosarium 404)
        concept_pages = {
            "produk_saham": "https://www.idx.co.id/id/produk/saham/",
            "idx_syariah": "https://www.idx.co.id/id/idx-syariah/produk-syariah/",
        }
        for key, url in concept_pages.items():
            print(f"--> Membuka {key}...")
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
            paragraphs = [
                el.inner_text().strip()
                for el in page.locator("main h1, main h2, main h3, main p, main li").all()
                if 15 <= len(el.inner_text().strip()) <= 400
            ]
            edu_concepts[key] = {"url": url, "title": page.title(), "snippets": paragraphs[:40]}
            print(f"    Title: {page.title()} | Snippets: {len(paragraphs)}")

        context.close()

    with open("data/idx_targeted_stocks.json", "w", encoding="utf-8") as f:
        json.dump(stock_profiles, f, indent=2, ensure_ascii=False)
    with open("data/idx_concepts_raw.json", "w", encoding="utf-8") as f:
        json.dump(edu_concepts, f, indent=2, ensure_ascii=False)
    with open("data/idx_data_apis.json", "w", encoding="utf-8") as f:
        json.dump(captured_api, f, indent=2, ensure_ascii=False)

    print("\n=== SELESAI TARGETED SCRAPE ===")
    print("API data tertangkap:", list(captured_api.keys()))

if __name__ == "__main__":
    scrape_targeted()