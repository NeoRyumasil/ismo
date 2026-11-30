import json
import os
from playwright.sync_api import sync_playwright

os.makedirs("data", exist_ok=True)

def scrape_idx_stealth():
    captured_api = {}
    dom_fallback = {}

    with sync_playwright() as p:
        # Gunakan channel="chrome" (atau ganti jadi "msedge" jika pakai Microsoft Edge)
        context = p.chromium.launch_persistent_context(
            user_data_dir="./tmp_profile",
            channel="chrome",  # kalau error chrome tidak ditemukan, ganti "msedge"
            headless=False,
            viewport={"width": 1366, "height": 800},
            ignore_default_args=["--enable-automation"],
            args=["--disable-blink-features=AutomationControlled"],
        )
        page = context.pages[0]

        # Hapus jejak navigator.webdriver sebelum halaman dimuat
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        def handle_response(response):
            url = response.url
            if "idx.co.id/primary/" in url and response.status == 200:
                if "application/json" in response.headers.get("content-type", ""):
                    try:
                        endpoint = url.split("?")[0].split("/")[-1]
                        captured_api[endpoint] = {"url": url, "data": response.json()}
                        print(f"[API CAPTURED] {endpoint}")
                    except Exception:
                        pass

        page.on("response", handle_response)

        # Mulai dari beranda dulu biar cookies Cloudflare terbentuk natural
        print("Membuka beranda IDX...")
        page.goto("https://www.idx.co.id/id", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        pages = {
            "notasi_khusus": "https://www.idx.co.id/id/perusahaan-tercatat/notasi-khusus/",
            "daftar_saham": "https://www.idx.co.id/id/data-pasar/data-saham/daftar-saham/",
            "glosarium": "https://www.idx.co.id/id/berita/glosarium/",
        }

        for name, url in pages.items():
            print(f"--> Membuka {name}...")
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)

            rows = page.locator("table tbody tr")
            table_data = []
            for i in range(min(rows.count(), 35)):
                cells = [c.inner_text().strip() for c in rows.nth(i).locator("td").all()]
                if any(cells):
                    table_data.append(cells)

            dom_fallback[name] = {
                "url": url,
                "title": page.title(),
                "table_rows_sample": table_data,
            }
            print(f"    Title: {page.title()} | Rows: {len(table_data)}")

        context.close()

    with open("data/idx_api_raw.json", "w", encoding="utf-8") as f:
        json.dump(captured_api, f, indent=2, ensure_ascii=False)
    with open("data/idx_dom_raw.json", "w", encoding="utf-8") as f:
        json.dump(dom_fallback, f, indent=2, ensure_ascii=False)
    print("Selesai! Cek folder data/")

if __name__ == "__main__":
    scrape_idx_stealth()