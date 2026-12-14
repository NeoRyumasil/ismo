# ISMO (Indonesian Stock Market Ontology) & ISMO Assistant Chatbot

Proyek ini membangun representasi pengetahuan semantik pasar modal Indonesia dan antarmuka tanya-jawab cerdas di atasnya. Sistem terdiri dari dua komponen utama:

1. **Ontologi ISMO (`Ontology/ismo_inferred.ttl`)**: *Knowledge Graph* formal berbasis OWL 2 untuk domain pasar modal Indonesia (**BEI** & **OJK**) yang memodelkan emiten dan saham tercatat (`IDXListedShare`), status kepatuhan syariah berdasarkan Daftar Efek Syariah (DES OJK), papan pencatatan (`MainBoard`, `DevelopmentBoard`, `WatchlistBoard`, dll.), notasi khusus BEI, mekanisme perdagangan (*Continuous Auction* & *Full Call Auction*), aturan *Auto Rejection* (ARA/ARB), serta aksi korporasi (dividen tunai, *stock split*, *rights issue*).
2. **ISMO Assistant Chatbot (`Chatbot/`)**: Aplikasi chatbot tanya-jawab *Competency Questions* (CQs) berbasis arsitektur **Ontology-Backed LLM Tool Calling + SPARQL**. Chatbot menggunakan Groq LLM untuk memetakan pertanyaan data spesifik ke eksekusi query SPARQL terhadap ontologi ISMO sehingga bebas halusinasi, namun tetap dapat menjawab pertanyaan edukasi umum seputar persahaman dan pasar modal.

---

## Arsitektur Sistem

Alur pemrosesan pertanyaan dari pengguna hingga eksekusi query ke *Knowledge Graph* ISMO digambarkan pada diagram berikut:

```mermaid
flowchart LR
    U["User / Investor"] -->|"Pertanyaan (Bahasa Indonesia)"| ST["Streamlit UI (Chatbot/frontend/app.py)"]
    ST -->|"POST /chat & GET /health"| FA["FastAPI Orchestrator (Chatbot/backend/main.py)"]
    FA -->|"Prompt + Tools Schema + Chat History"| LLM["Groq LLM (Tool Calling)"]
    LLM -->|"Tool Call (Nama Tool & Argumen)"| TE["Tool Executor (rdflib + SPARQL)"]
    TE -->|"Query SELECT In-Memory"| KG[("ismo_inferred.ttl (26.940 Triples)")]
    KG -->|"Hasil Terstruktur (raw_result)"| TE
    TE -->|"JSON Tool Output"| LLM
    LLM -->|"Jawaban Markdown Grounded"| FA
    FA -->|"JSON Response (answer, tool_used, tool_args, raw_result)"| ST
    ST -->|"Jawaban + Expander Transparansi Tool"| U
```

### Peran Setiap Komponen

| Komponen | Lokasi File | Peran Utama |
| :--- | :--- | :--- |
| **Streamlit UI** | `Chatbot/frontend/app.py` | Antarmuka chat interaktif, indikator status backend (`GET /health`), tombol contoh *Competency Questions* (CQs), pengelolaan sesi (`st.session_state`), serta expander transparansi *tool calling* (`st.dataframe` / `st.json`). |
| **FastAPI Orchestrator** | `Chatbot/backend/main.py` | Memuat `ismo_inferred.ttl` sekali saat startup (`lifespan`), mengelola CORS, menerapkan *system prompt & guardrails*, serta menjalankan *tool-calling loop* dengan Groq API. |
| **API Schemas** | `Chatbot/backend/schemas.py` | Validasi kontrak request/response Pydantic (`HealthResponse`, `ChatRequest`, `ChatResponse`) antara Frontend dan Backend. |
| **Tool Executor (SPARQL)** | `Chatbot/backend/tools.py` | Menyediakan 7 fungsi query SPARQL *read-only* di atas graf `rdflib` *in-memory* beserta definisi `TOOLS_SCHEMA` untuk Groq Function Calling. |
| **Inferred Knowledge Graph** | `Ontology/ismo_inferred.ttl` | Ontologi ISMO yang telah melalui proses *reasoning* (inferensi kelas otomatis seperti `ShariaCompliantShare`, `FlaggedShariaShare`, `WatchlistListedShare`, `HighRiskWatchlistShare`, dan `PreOpeningEligibleShare` sudah termaterialisasi). |

---

## Tech Stack

- **Frontend**: Streamlit (Python), `requests`, `pandas`
- **Backend / Orchestrator**: FastAPI, Uvicorn, Pydantic, `python-dotenv` (Python)
- **LLM Engine**: Groq API (model default: `openai/gpt-oss-20b`)
- **Knowledge Graph & Query**: `rdflib` (eksekusi SPARQL *in-memory* tanpa database eksternal)
- **Validasi & Evaluasi Ontologi**: Pellet Reasoner (`owlready2`), SHACL (`pyshacl`), dan Audit Rigiditas OntoClean

---

## Ringkasan Kualitas & Evaluasi Ontologi

Ontologi ISMO telah melalui tiga tahap pengujian kualitas (script pengujian tersedia pada folder `Scripts/Tester/`):

| Dimensi Evaluasi | Alat / Metodologi | Hasil Evaluasi |
| :--- | :--- | :--- |
| **Konsistensi Logika** | Pellet Reasoner (`Scripts/Tester/reasoner_test.py`) | **Konsisten**, **0 *unsatisfiable class***. Seluruh hasil inferensi kelas dan properti (26.940 triple) telah termaterialisasi ke dalam `Ontology/ismo_inferred.ttl`. |
| **Validitas Struktur Data** | SHACL (`Ontology/ismo_shape.ttl`, `Scripts/Tester/shape_test.py`, `Report/shacl_report.ttl`) | **`CONFORMS`** (**0 *Violation***, **0 *Warning***). |
| **Audit Rigiditas Taksonomi** | OntoClean (`Scripts/Tester/rigidity_test.py`) | **64 kelas teranotasi** (`+R` *Rigid* dan `-R` *Anti-Rigid/Non-Rigid*), **0 pelanggaran baku** (`-R -> +R`), disertai **17 catatan *design trade-off*** (`+R -> -R`) yang disengaja untuk mendukung klasifikasi otomatis oleh reasoner Pellet. |

---

## Struktur Direktori

```text
ismo/
├── Ontology/
│   ├── ismo.ttl                         # Ontologi dasar ISMO (TBox + ABox awal)
│   ├── ismo_inferred.ttl                # Ontologi ISMO hasil populasi & inferensi Pellet (dipakai Chatbot)
│   └── ismo_shape.ttl                   # Definisi constraint SHACL untuk validasi graf
├── Chatbot/
│   ├── backend/
│   │   ├── __init__.py
│   │   ├── main.py                      # Entry point FastAPI, CORS, lifespan, & Groq tool-calling loop
│   │   ├── schemas.py                   # Pydantic models untuk kontrak API (/health, /chat)
│   │   └── tools.py                     # 7 fungsi SPARQL (rdflib) & TOOLS_SCHEMA untuk Groq
│   ├── frontend/
│   │   └── app.py                       # Antarmuka Chatbot Streamlit (ISMO Assistant)
│   ├── .env.example                     # Template environment variable Chatbot
│   └── requirements.txt                 # Dependensi khusus aplikasi Chatbot
├── Report/
│   └── shacl_report.ttl                 # Laporan hasil validasi SHACL
├── Scripts/
│   ├── Generator/                       # Generator dataset istilah, populasi TTL, SHACL shape, & cleaner
│   │   ├── generate_daftar_istilah.py
│   │   ├── generate_shape.py
│   │   ├── ontology_cleaner.py
│   │   └── populate_ismo.py
│   ├── Parser/                          # Parser data IDX & DES OJK
│   │   ├── parse_idx_clean.py
│   │   ├── parse_ojk_des.py
│   │   └── parser_ismo.py
│   ├── Scrapper/                        # Scraper data emiten & notasi IDX
│   │   ├── scrape_idx.py
│   │   └── scrape_idx_emiten.py
│   └── Tester/                          # Pengujian Reasoner Pellet, SHACL, & OntoClean
│       ├── reasoner_test.py
│       ├── rigidity_test.py
│       └── shape_test.py
├── Data/                                # Dataset referensi BEI, DES OJK, Excel, & regulasi PDF
├── requirements.txt                     # Dependensi proyek root
└── README.md
```

---

## Daftar Tools & Cakupan Competency Questions (CQs)

Seluruh query data faktual dijalankan melalui 7 fungsi SPARQL pada `Chatbot/backend/tools.py` menggunakan namespace `ismo: <http://www.semanticweb.org/ismo/ontologies/2026/ismo#>`:

| Nama Tool | Parameter | Fungsi & Cakupan CQs |
| :--- | :--- | :--- |
| `get_stock_detail` | `ticker: str` | Mengambil profil lengkap saham berdasarkan `ismo:tickerSymbol` (*case-insensitive*): `displayCode`, `issuerName`, `sector`, `listedOnBoard`, `tradedWithMechanism`, `listingDate`, status syariah (`ShariaCompliantShare` / `NonShariaShare`), `referencePrice`, `minPriceIDR`, `araPercentage`, `arbPercentage`, daftar `hasSpecialNotation`, keanggotaan indeks, serta flag kelas inferred (`FlaggedShariaShare`, `WatchlistListedShare`, `HighRiskWatchlistShare`, `PreOpeningEligibleShare`). |
| `get_flagged_sharia_shares` | `limit: int = 50` | Mengambil daftar saham syariah (DES OJK) yang memiliki notasi khusus BEI (`ismo:FlaggedShariaShare`) beserta `tickerSymbol`, `displayCode`, `issuerName`, `listedOnBoard`, dan `notationCode`. |
| `get_watchlist_shares` | `high_risk_only: bool = False`, `limit: int = 50` | Mengambil daftar saham pada Papan Pemantauan Khusus / FCA (`ismo:WatchlistListedShare`), atau memfilter khusus saham berisiko tinggi (`ismo:HighRiskWatchlistShare`) jika `high_risk_only=True`, beserta `referencePrice` dan kode notasinya. |
| `get_dividend_schedule` | `ticker: str` | Mengambil jadwal dan nominal aksi korporasi dividen (`ismo:DividendAction`) milik ticker tertentu: `dividendType`, `cumDate`, `exDate`, `recordingDate`, `paymentDate`, `dividendPerShareIDR`, dan `totalCashDividendIDR`. |
| `get_notation_meaning` | `notation_code: str` | Mengambil arti resmi BEI dan kategori subclass (`ismo:SpecialNotation`) berdasarkan kode huruf notasi khusus (`X`, `E`, `L`, `Y`, `M`, `F`, dll.). |
| `get_preopening_eligible_shares` | `limit: int = 50` | Mengambil daftar saham yang berhak mengikuti sesi Pre-Opening BEI (`ismo:PreOpeningEligibleShare`) beserta papan dan mekanisme perdagangannya. |
| `run_custom_sparql` | `sparql_query: str` | *Fallback* untuk pertanyaan agregasi/filter spesifik di luar 6 tool utama (misal menghitung total saham syariah atau filter per sektor/indeks). Dilengkapi validasi keamanan yang **hanya mengizinkan query `SELECT` *read-only*** (menolak `INSERT`, `DELETE`, `DROP`, `CONSTRUCT`, `ASK`, dll.) dengan batas maksimum 100 baris. |

### Guardrails & Perilaku Chatbot

Aturan *system prompt* pada `Chatbot/backend/main.py` membagi respons chatbot ke dalam 3 jalur:
1. **Pertanyaan Data Spesifik / CQs (Wajib Tool Calling)**: Untuk pertanyaan data emiten/saham, status DES OJK, papan pencatatan, notasi khusus, atau jadwal dividen, LLM wajib memanggil tool SPARQL dan menyusun jawaban **hanya dari `raw_result`**. Jika data tidak ditemukan, chatbot akan menyatakan secara jujur bahwa data tidak tersedia di ontologi ISMO.
2. **Pertanyaan Edukasi Umum Persahaman (Tanpa Tool)**: Untuk konsep/istilah umum pasar modal (misal *"Apa itu ARA dan ARB?"*, *"Apa fungsi Cum Date dan Ex Date?"*, *"Apa perbedaan saham syariah dan konvensional?"*), LLM diperbolehkan menjawab langsung tanpa memanggil tool (`tool_used: null`).
3. **Pertanyaan di Luar Domain Pasar Modal (Penolakan Sopan)**: Topik di luar ranah persahaman/pasar modal (resep masakan, koding umum, politik, olahraga, dll.) akan ditolak dengan sopan tanpa memanggil tool.

---

## Panduan Instalasi & Menjalankan Aplikasi

### Prasyarat
- **Python 3.10+**
- **Groq API Key** (dapat diperoleh melalui [console.groq.com](https://console.groq.com))
- **Java JRE/JDK** *(opsional, hanya diperlukan jika ingin menjalankan ulang Pellet Reasoner melalui `Scripts/Tester/reasoner_test.py`)*

### Langkah Setup
1. Masuk ke direktori `Chatbot/`:
   ```bash
   cd Chatbot
   ```
2. Install dependensi Python:
   ```bash
   pip install -r requirements.txt
   ```
3. Salin file `.env.example` menjadi `.env`:
   - **Windows (PowerShell)**:
     ```powershell
     Copy-Item .env.example .env
     ```
   - **macOS / Linux**:
     ```bash
     cp .env.example .env
     ```
4. Buka `Chatbot/.env` dan sesuaikan isinya:
   ```env
   GROQ_API_KEY=gsk_isi_api_key_groq_anda_di_sini
   GROQ_MODEL=openai/gpt-oss-20b
   ONTOLOGY_PATH=../Ontology/ismo_inferred.ttl
   ```

### Menjalankan Aplikasi

Jalankan Backend dan Frontend pada **dua terminal terpisah** dari dalam folder `Chatbot/`:

- **Terminal 1 — Menjalankan Backend FastAPI** (`http://localhost:8000`):
  ```bash
  cd Chatbot
  python -m uvicorn backend.main:app --reload --port 8000
  ```
  Verifikasi status backend melalui `http://localhost:8000/health` (menampilkan `{"status": "ok", "triples_loaded": 26940}`) atau dokumentasi interaktif Swagger di `http://localhost:8000/docs`.

- **Terminal 2 — Menjalankan Frontend Streamlit** (`http://localhost:8501`):
  ```bash
  cd Chatbot
  streamlit run frontend/app.py
  ```
  *(Opsional: jika backend berjalan di alamat berbeda, atur environment variable `BACKEND_URL` sebelum menjalankan Streamlit).*

---

## Batasan Sistem (Limitations)

- **Data Bersifat *Snapshot* Statis**: Seluruh data emiten, harga referensi, notasi khusus, daftar DES OJK, dan jadwal dividen mengikuti *snapshot* yang tersimpan pada `Ontology/ismo_inferred.ttl`, bukan data harga pasar atau keterbukaan informasi *real-time* dari BEI/OJK.
- **Penyimpanan Riwayat Percakapan Sementara**: Riwayat chat hanya disimpan di memori sesi browser melalui `st.session_state` pada Streamlit dan belum terhubung ke database permanen (riwayat akan terhapus jika halaman dimuat ulang atau tombol *Reset Percakapan* ditekan).
- **Bukan Rekomendasi Investasi**: Informasi yang diberikan ISMO Assistant bersifat informatif dan edukatif berdasarkan pengetahuan ontologi, bukan nasihat transaksi jual/beli efek.
