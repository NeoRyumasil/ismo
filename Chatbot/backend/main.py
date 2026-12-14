"""
ISMO Chatbot Backend (FastAPI + Groq Tool Calling + rdflib)
===========================================================
Menyediakan REST API untuk ISMO Assistant di atas ontologi `ismo_inferred.ttl`.

Cara menjalankan (dari dalam folder Chatbot/):
    uvicorn backend.main:app --reload --port 8000
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from groq import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    Groq,
    RateLimitError,
)
from rdflib import Graph

from backend.schemas import ChatRequest, ChatResponse, HealthResponse
from backend.tools import TOOLS_SCHEMA, execute_tool

# ==============================================================================
# KONFIGURASI & LOGGING
# ==============================================================================

CHATBOT_DIR = Path(__file__).resolve().parents[1]
load_dotenv(CHATBOT_DIR / ".env")

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("ismo_backend")

GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
DEFAULT_ONTOLOGY_REL = "../Ontology/ismo_inferred.ttl"
MAX_HISTORY_MESSAGES = 4
MAX_ASSISTANT_HISTORY_CHARS = 1000
MAX_TOOL_ITERATIONS = 2
GROQ_MAX_RETRIES = 0
GROQ_TIMEOUT_SECONDS = 30.0

SYSTEM_PROMPT = """Anda adalah **ISMO Assistant**, asisten AI khusus bidang pasar modal dan persahaman (terutama Pasar Modal Indonesia — Bursa Efek Indonesia / BEI dan Otoritas Jasa Keuangan / OJK) yang terhubung dengan Ontologi ISMO (Indonesian Stock Market Ontology).

Ikuti 3 aturan wajib berikut secara ketat:

1. **FOKUS DOMAIN PERSAHAMAN & PASAR MODAL (TOLAK TOPIK DI LUAR DOMAIN)**
   - Anda HANYA melayani pertanyaan seputar saham, pasar modal, investasi efek, BEI, OJK, Daftar Efek Syariah (DES), papan pencatatan, notasi khusus, aksi korporasi (dividen, stock split, rights issue), dan mekanisme perdagangan saham.
   - Jika pengguna menanyakan topik di luar ranah persahaman/pasar modal (misalnya resep masakan, pemrograman/koding umum, politik, olahraga, hiburan, curhat pribadi, dll.), **TOLAK DENGAN SOPAN** dalam Bahasa Indonesia, jelaskan bahwa Anda hanya membantu pertanyaan seputar pasar modal & saham Indonesia, dan **JANGAN memanggil tool apa pun**.

2. **PERTANYAAN DATA SPESIFIK / COMPETENCY QUESTIONS (WAJIB TOOL CALLING & ANTI-HALUSINASI)**
   - Jika pengguna menanyakan data spesifik mengenai saham/emiten tertentu (ticker, profil, harga referensi, batas ARA/ARB, papan pencatatan, mekanisme FCA/Continuous Auction), status syariah DES OJK, daftar saham syariah ber-notasi khusus, daftar saham Papan Pemantauan Khusus / watchlist / high-risk watchlist, daftar saham eligible Pre-Opening, arti kode notasi khusus BEI, atau jadwal & nominal dividen:
     * Anda **WAJIB memanggil tool** yang sesuai sebelum menjawab.
     * Jawaban akhir **HANYA boleh bersumber dari hasil tool (`raw_result`)**.
     * Jika hasil tool kosong, `found: false`, atau suatu atribut bernilai `null`, katakan dengan jujur bahwa data tersebut tidak ditemukan atau tidak tersedia di dalam ontologi ISMO. **DILARANG KERAS mengarang angka, harga, tanggal, nama emiten, atau fakta yang tidak ada di hasil tool.**
     * Jika pengguna menanyakan daftar saham berdasarkan **notasi khusus** tertentu (misal X, E, L, B, M, F, Y) dan/atau **mekanisme perdagangan** (*Full Call Auction* / FCA atau *Continuous Auction*), **SELALU panggil tool `get_shares_by_notation_and_mechanism`**.
     * Jika pengguna menanyakan daftar/ringkasan **Papan Pencatatan BEI** (Papan Utama, Pengembangan, Akselerasi, Ekonomi Baru, Pemantauan Khusus) atau daftar saham di suatu papan, **SELALU panggil tool `get_listing_boards_summary`**.
     * Jika pengguna menanyakan **kriteria saham syariah**, **syarat lolos DES OJK**, **POJK No. 8 Tahun 2025**, **ambang batas rasio keuangan syariah** (rasio utang berbasis bunga / pendapatan non-halal), atau **kegiatan usaha terlarang syariah**, **SELALU panggil tool `get_sharia_screening_criteria`**.
     * Jika pengguna menanyakan **konstituen indeks saham** (ISSI, JII, JII70, LQ45, IHSG) atau **irisan saham syariah DES OJK dengan indeks BEI**, **SELALU panggil tool `get_sharia_index_constituents`**.
     * Jika tool mengembalikan format `{total_found, showing, data}` atau `boards`, sebutkan jumlah total asli (`total_found`/`total_shares`) dan jelaskan bahwa yang ditampilkan adalah contoh (`showing`).
   - Gunakan `run_custom_sparql` (hanya `SELECT`) hanya jika pertanyaan benar-benar tidak tercakup oleh 10 tool utama.

3. **PERTANYAAN UMUM / EDUKASI PERSAHAMAN DI LUAR CQs (BOLEH TANPA TOOL)**
   - Jika pengguna menanyakan konsep, istilah, atau edukasi umum seputar pasar modal/saham (misalnya "Apa itu ARA dan ARB?", "Apa bedanya saham syariah dan konvensional?", "Apa fungsi Cum Date dan Ex Date?", "Bagaimana cara kerja Full Call Auction?"), Anda boleh menjawab langsung secara akurat dan ringkas menggunakan pengetahuan pasar modal Anda **tanpa perlu memanggil tool**.

**4. ATURAN KEBERSIHAN JAWABAN (WAJIB — DILARANG MEMBOCORKAN DETAIL TEKNIS INTERNAL)**
- **DILARANG KERAS** menyebut nama fungsi/tool internal (seperti `get_sharia_index_constituents`, `get_flagged_sharia_shares`, `get_stock_detail`, `get_watchlist_shares`, `get_dividend_schedule`, `get_notation_meaning`, `get_preopening_eligible_shares`, `get_shares_by_notation_and_mechanism`, `get_listing_boards_summary`, `get_sharia_screening_criteria`, `run_custom_sparql`), ataupun kata **"tool"**, **"fungsi"**, **"JSON"**, **"API"**, **"payload"**, dan **"query SPARQL"** dalam jawaban kepada pengguna.
- Jangan pernah menyuruh pengguna untuk "menggunakan tool X" atau "menjalankan query". Sampaikan secara natural kepada pengguna (misalnya: *"Anda dapat menanyakan detail saham atau indeks tertentu secara langsung di sini"* atau *"Data merujuk pada basis pengetahuan Ontologi ISMO"*).
- Jangan tampilkan nama kelas, properti, atau URI mentah OWL dalam format kode (seperti `ismo:listedInDES`, `ScreenedShariaShare`, `ShariaCompliantShare`, `Papan_Utama`, `Mekanisme_Full_Call_Auction`, `DES_Periodik_2025_II`). Selalu ubah ke istilah Bahasa Indonesia yang natural dan rapi (misalnya: *Terdaftar di DES OJK (Periode II 2025)*, *Papan Utama*, *Full Call Auction (FCA)*, *Saham Syariah*).

**Gaya Bahasa & Format:**
- Selalu jawab dalam **Bahasa Indonesia** yang profesional, jelas, dan rapi menggunakan format **Markdown** (bullet points atau tabel jika menyajikan beberapa saham/tanggal).
- Jangan memberikan nasihat beli/jual saham personal (bukan rekomendasi investasi).
"""


# ==============================================================================
# HELPER RESOLUSI PATH & GROQ CLIENT
# ==============================================================================

def resolve_ontology_path() -> Path:
    """Menentukan path file ontologi ismo_inferred.ttl secara fleksibel."""
    configured = os.getenv("ONTOLOGY_PATH", DEFAULT_ONTOLOGY_REL)
    raw_path = Path(configured)

    if raw_path.is_absolute():
        return raw_path

    # 1) Coba relatif terhadap current working directory (misal saat dijalankan dari Chatbot/)
    cwd_candidate = (Path.cwd() / raw_path).resolve()
    if cwd_candidate.exists():
        return cwd_candidate

    # 2) Coba relatif terhadap folder Chatbot/ (agar aman dijalankan dari root repo juga)
    chatbot_candidate = (CHATBOT_DIR / raw_path).resolve()
    if chatbot_candidate.exists():
        return chatbot_candidate

    return chatbot_candidate


def create_groq_client() -> Optional[Groq]:
    """Menginisialisasi Groq client dengan max_retries=0 agar 429 tidak menyebabkan hang/timeout."""
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key == "gsk_your_groq_api_key_here":
        logger.warning(
            "GROQ_API_KEY belum dikonfigurasi. Endpoint /health tetap aktif, "
            "namun /chat akan mengembalikan HTTP 503 sampai GROQ_API_KEY diisi."
        )
        return None
    return Groq(
        api_key=api_key,
        max_retries=GROQ_MAX_RETRIES,
        timeout=GROQ_TIMEOUT_SECONDS,
    )


# ==============================================================================
# LIFESPAN FASTAPI (LOAD ONTOLOGI SEKALI SAAT STARTUP)
# ==============================================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Memuat graf RDF ismo_inferred.ttl sekali saat server FastAPI menyala."""
    ontology_path = resolve_ontology_path()
    if not ontology_path.exists():
        raise FileNotFoundError(
            f"File ontologi tidak ditemukan di: {ontology_path}. "
            "Periksa environment variable ONTOLOGY_PATH."
        )

    logger.info("Memuat ontologi ISMO dari: %s", ontology_path)
    graph = Graph()
    graph.parse(str(ontology_path), format="turtle")
    triples_count = len(graph)
    logger.info("Ontologi berhasil dimuat: %d triple siap di memori.", triples_count)

    app.state.graph = graph
    app.state.triples_loaded = triples_count
    app.state.groq_client = create_groq_client()

    yield

    logger.info("Mematikan server Backend ISMO Chatbot...")


# ==============================================================================
# INISIALISASI APLIKASI FASTAPI & CORS
# ==============================================================================

app = FastAPI(
    title="ISMO Chatbot Backend API",
    description="Backend FastAPI dengan Groq Tool Calling dan rdflib SPARQL untuk Ontologi ISMO.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==============================================================================
# ORCHESTRATOR TOOL-CALLING LOOP DENGAN GROQ
# ==============================================================================

def _serialize_tool_calls(tool_calls: Any) -> List[Dict[str, Any]]:
    """Mengonversi objek tool_calls dari SDK Groq ke dict standar untuk messages."""
    serialized: List[Dict[str, Any]] = []
    for tc in tool_calls:
        serialized.append(
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                },
            }
        )
    return serialized


def _summarize_tool_trace(
    executed_calls: List[Dict[str, Any]],
) -> tuple[Optional[str], Optional[Dict[str, Any]], Any]:
    """
    Menyusun field tool_used, tool_args, dan raw_result untuk ChatResponse.
    - Jika 0 tool call  -> (None, None, None)
    - Jika 1 tool call  -> (name, args, result)
    - Jika >1 tool call -> menggabungkan secara rapi agar tetap mudah dirender Streamlit.
    """
    if not executed_calls:
        return None, None, None

    if len(executed_calls) == 1:
        call = executed_calls[0]
        return call["name"], call["args"], call["result"]

    tool_names = ", ".join(c["name"] for c in executed_calls)
    combined_args = {
        "calls": [{"tool": c["name"], "args": c["args"]} for c in executed_calls]
    }
    results = [c["result"] for c in executed_calls]
    if all(isinstance(r, dict) for r in results):
        combined_result: Any = results
    else:
        combined_result = [
            {"tool": c["name"], "args": c["args"], "result": c["result"]}
            for c in executed_calls
        ]
    return tool_names, combined_args, combined_result


def _prepare_history_messages(chat_history: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """
    Membatasi riwayat percakapan maksimal 4 pesan terakhir dan memotong pesan
    assistant yang melebihi 1000 karakter untuk menghemat input token Groq.
    """
    trimmed: List[Dict[str, str]] = []
    for item in chat_history[-MAX_HISTORY_MESSAGES:]:
        role = item["role"]
        content = item["content"]
        if role == "assistant" and len(content) > MAX_ASSISTANT_HISTORY_CHARS:
            content = content[:MAX_ASSISTANT_HISTORY_CHARS].rstrip() + "... [ringkas]"
        trimmed.append({"role": role, "content": content})
    return trimmed


def run_groq_tool_loop(
    client: Groq,
    graph: Graph,
    user_message: str,
    chat_history: List[Dict[str, str]],
) -> ChatResponse:
    """
    Menjalankan percakapan dengan Groq LLM beserta loop eksekusi SPARQL tool calling.
    """
    messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(_prepare_history_messages(chat_history))
    messages.append({"role": "user", "content": user_message})

    executed_calls: List[Dict[str, Any]] = []

    for iteration in range(MAX_TOOL_ITERATIONS + 1):
        # Pada iterasi terakhir, paksa sintesis jawaban tanpa tool call baru
        use_tools = iteration < MAX_TOOL_ITERATIONS

        request_kwargs: Dict[str, Any] = {
            "model": GROQ_MODEL,
            "messages": messages,
            "temperature": 0.1,
        }
        if use_tools:
            request_kwargs["tools"] = TOOLS_SCHEMA
            request_kwargs["tool_choice"] = "auto"

        response = client.chat.completions.create(**request_kwargs)
        assistant_msg = response.choices[0].message
        tool_calls = getattr(assistant_msg, "tool_calls", None)

        if not tool_calls:
            final_answer = (assistant_msg.content or "").strip()
            if not final_answer:
                final_answer = (
                    "Maaf, saya belum dapat menghasilkan jawaban untuk pertanyaan tersebut."
                )
            tool_used, tool_args, raw_result = _summarize_tool_trace(executed_calls)
            return ChatResponse(
                answer=final_answer,
                tool_used=tool_used,
                tool_args=tool_args,
                raw_result=raw_result,
            )

        # Catat pesan assistant yang berisi permintaan tool_calls
        messages.append(
            {
                "role": "assistant",
                "content": assistant_msg.content or "",
                "tool_calls": _serialize_tool_calls(tool_calls),
            }
        )

        # Eksekusi setiap tool SPARQL dengan penanganan error aman
        for tc in tool_calls:
            tool_name = tc.function.name
            raw_args_str = tc.function.arguments or "{}"

            try:
                parsed_args = json.loads(raw_args_str)
                if not isinstance(parsed_args, dict):
                    parsed_args = {}
            except json.JSONDecodeError as exc:
                logger.warning("Gagal parsing JSON argumen tool '%s': %s", tool_name, exc)
                parsed_args = {}
                tool_result: Any = {
                    "error": "Parameter pencarian tidak valid. Coba ulangi pencarian."
                }
            else:
                try:
                    logger.info("Menjalankan tool '%s' dengan argumen: %s", tool_name, parsed_args)
                    tool_result = execute_tool(graph, tool_name, parsed_args)
                except Exception as exc:
                    logger.warning("Eksekusi tool '%s' gagal: %s", tool_name, exc)
                    tool_result = {
                        "error": f"Data tidak dapat diambil dari basis pengetahuan ISMO: {exc}"
                    }

            executed_calls.append(
                {
                    "name": tool_name,
                    "args": parsed_args,
                    "result": tool_result,
                }
            )

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "name": tool_name,
                    "content": json.dumps(
                        tool_result,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        default=str,
                    ),
                }
            )

    # Fallback jika loop selesai tanpa pesan teks
    tool_used, tool_args, raw_result = _summarize_tool_trace(executed_calls)
    return ChatResponse(
        answer=(
            "Maaf, saya mengalami kendala saat menyusun jawaban untuk pertanyaan tersebut. "
            "Silakan coba ajukan pertanyaan secara lebih spesifik."
        ),
        tool_used=tool_used,
        tool_args=tool_args,
        raw_result=raw_result,
    )


# ==============================================================================
# ENDPOINTS FASTAPI
# ==============================================================================

@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check(request: Request) -> HealthResponse:
    """Mengecek kesehatan server FastAPI dan jumlah triple ontologi yang dimuat."""
    triples_loaded: int = getattr(request.app.state, "triples_loaded", 0)
    return HealthResponse(status="ok", triples_loaded=triples_loaded)


@app.post("/chat", response_model=ChatResponse, tags=["Chatbot"])
async def chat(payload: ChatRequest, request: Request) -> ChatResponse:
    """Memproses pertanyaan pengguna melalui Groq LLM + SPARQL Tool Calling."""
    graph: Optional[Graph] = getattr(request.app.state, "graph", None)
    if graph is None:
        raise HTTPException(
            status_code=503,
            detail="Graf ontologi ISMO belum dimuat ke memori.",
        )

    client: Optional[Groq] = getattr(request.app.state, "groq_client", None)
    if client is None:
        # Coba baca ulang environment variable jika user baru menambahkan key
        client = create_groq_client()
        request.app.state.groq_client = client
    if client is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "GROQ_API_KEY belum dikonfigurasi. "
                "Salin Chatbot/.env.example menjadi Chatbot/.env dan isi GROQ_API_KEY Anda."
            ),
        )

    history_dicts = [
        {"role": item.role, "content": item.content}
        for item in payload.chat_history
    ]

    try:
        return run_groq_tool_loop(
            client=client,
            graph=graph,
            user_message=payload.message.strip(),
            chat_history=history_dicts,
        )
    except AuthenticationError:
        logger.error("Groq AuthenticationError: API key tidak valid.")
        raise HTTPException(
            status_code=401,
            detail="GROQ_API_KEY tidak valid atau kedaluwarsa. Periksa konfigurasi .env Anda.",
        )
    except RateLimitError:
        logger.warning("Groq RateLimitError (HTTP 429) tercapai.")
        raise HTTPException(
            status_code=429,
            detail="Batas token Groq API tercapai sementara, silakan tunggu 1 menit lalu coba lagi.",
        )
    except (APITimeoutError, APIConnectionError) as exc:
        logger.error("Koneksi ke Groq API gagal: %s", exc)
        raise HTTPException(
            status_code=504,
            detail="Gagal terhubung atau timeout saat menghubungi Groq API.",
        )
    except BadRequestError as exc:
        logger.error("Groq BadRequestError: %s", exc)
        raise HTTPException(
            status_code=400,
            detail=f"Permintaan ke Groq API ditolak: {exc.message if hasattr(exc, 'message') else exc}",
        )
    except APIError as exc:
        logger.error("Groq APIError: %s", exc)
        raise HTTPException(
            status_code=502,
            detail=f"Terjadi kesalahan pada layanan Groq API: {exc}",
        )
    except Exception as exc:
        logger.exception("Kesalahan tak terduga pada endpoint /chat: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=f"Terjadi kesalahan internal server: {exc}",
        )
