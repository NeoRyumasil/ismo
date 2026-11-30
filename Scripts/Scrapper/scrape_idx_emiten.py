import json
import os
from playwright.sync_api import sync_playwright

os.makedirs("data", exist_ok=True)
TICKERS = ["BBRI", "BBCA", "BMRI", "BRIS", "TLKM", "ASII", "ICBP"]

def scrape_emiten_profiles():
    profiles = {}
    captured_corporate_actions = {}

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
            if "idx.co.id" in url and response.status == 200:
                if "application/json" in response.headers.get("content-type", ""):
                    if any(k in url for k in ["GetCompanyProfilesDetail", "GetAnnouncement", "GetDividend", "GetStockList"]):
                        try:
                            key = url.split("?")[0].split("/")[-1]
                            captured_corporate_actions[f"{key}_{len(captured_corporate_actions)}"] = {
                                "url": url,
                                "data": response.json()
                            }
                            print(f"[DETAIL API CAPTURED] {key}")
                        except Exception:
                            pass

        page.on("response", handle_response)

        # 1. Buka halaman profil per emiten (langsung dapat Papan Pencatatan, Sektor, Dividen)
        for t in TICKERS:
            url = f"https://www.idx.co.id/id/perusahaan-tercatat/profil-perusahaan-tercatat/{t}"
            print(f"--> Mengambil profil {t}...")
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)

            text_lines = [
                el.inner_text().strip()
                for el in page.locator("main td, main dd, main p").all()
                if 2 <= len(el.inner_text().strip()) <= 200
            ]
            profiles[t] = {"url": url, "title": page.title(), "extracted_fields": text_lines[:45]}
            print(f"    {t} selesai | Fields: {len(text_lines)}")

        context.close()

    with open("data/idx_emiten_profiles.json", "w", encoding="utf-8") as f:
        json.dump(profiles, f, indent=2, ensure_ascii=False)
    with open("data/idx_emiten_detail_apis.json", "w", encoding="utf-8") as f:
        json.dump(captured_corporate_actions, f, indent=2, ensure_ascii=False)
    print("\n=== SELESAI SCRAPE PROFIL EMITEN ===")

if __name__ == "__main__":
    scrape_emiten_profiles()