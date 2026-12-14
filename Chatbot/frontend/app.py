"""
ISMO Assistant - Streamlit Frontend (Dark Fintech / Subtle Glassmorphism)
=========================================================================
Antarmuka chatbot berbasis Streamlit untuk sistem ISMO
(Indonesian Stock Market Ontology) Chatbot.

Seluruh pertanyaan dikirim ke Backend FastAPI (default: http://localhost:8000,
dapat dikonfigurasi melalui environment variable BACKEND_URL).

Cara menjalankan (dari folder Chatbot/):
    streamlit run frontend/app.py
"""

from __future__ import annotations

import html
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, TypedDict

import pandas as pd
import requests
import streamlit as st

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


# ==============================================================================
# KONFIGURASI & KONSTANTA
# ==============================================================================

BACKEND_URL: str = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
HEALTH_TIMEOUT_SECONDS: float = 5.0
CHAT_TIMEOUT_SECONDS: float = 60.0

USER_AVATAR: str = ":material/person:"
ASSISTANT_AVATAR: str = ":material/monitoring:"

SAMPLE_COMPETENCY_QUESTIONS: List[str] = [
    "Saham syariah apa saja yang kena notasi khusus?",
    "Kapan jadwal dividen BBCA?",
    "Saham apa saja yang masuk Papan Pemantauan Khusus?",
    "Apakah saham BRIS dan BBRI termasuk saham syariah DES OJK?",
    "Apa arti notasi khusus E, L, dan X di BEI?",
]

WELCOME_QUICK_CARDS: List[Tuple[str, str]] = [
    ("Notasi Khusus Syariah", "Saham syariah apa saja yang kena notasi khusus?"),
    ("Jadwal Dividen Emiten", "Kapan jadwal dividen BBCA?"),
    ("Papan Pemantauan Khusus", "Saham apa saja yang masuk Papan Pemantauan Khusus?"),
    ("Status Syariah DES OJK", "Apakah saham BRIS dan BBRI termasuk saham syariah DES OJK?"),
]


# ==============================================================================
# CUSTOM CSS (DARK FINTECH / SUBTLE GLASSMORPHISM)
# ==============================================================================

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&family=JetBrains+Mono:wght@400;500&display=swap');

/* --- Base Typography & Background --- */
html, body, [class*="css"], .stApp {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
    color: #F8FAFC;
}

.stApp {
    background:
        radial-gradient(circle at 12% 8%, rgba(16, 185, 129, 0.08) 0%, transparent 38%),
        radial-gradient(circle at 88% 12%, rgba(56, 189, 248, 0.08) 0%, transparent 40%),
        linear-gradient(165deg, #0B1120 0%, #0F172A 55%, #0B1324 100%) !important;
}

/* --- Hide Default Streamlit Chrome (keep sidebar toggle accessible) --- */
#MainMenu,
footer,
.stDeployButton,
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"] {
    display: none !important;
    visibility: hidden !important;
}

header[data-testid="stHeader"] {
    background: transparent !important;
    height: 2.5rem !important;
}

/* --- Main Container Spacing --- */
.block-container {
    padding-top: 1.4rem !important;
    padding-bottom: 5.5rem !important;
    max-width: 1020px !important;
}

/* --- Compact Fintech Header --- */
.ismo-header {
    display: flex;
    flex-direction: column;
    gap: 0.45rem;
    padding: 0.25rem 0 1rem 0;
    margin-bottom: 1.1rem;
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}

.ismo-header-top {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.75rem;
}

.ismo-title {
    font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
    font-size: 1.85rem;
    font-weight: 800;
    letter-spacing: -0.025em;
    margin: 0;
    line-height: 1.15;
    background: linear-gradient(95deg, #F8FAFC 0%, #38BDF8 58%, #10B981 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}

.ismo-badges {
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.4rem;
}

.ismo-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.24rem 0.65rem;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.02em;
    color: #CBD5E1;
    background: rgba(30, 41, 59, 0.65);
    border: 1px solid rgba(148, 163, 184, 0.18);
    backdrop-filter: blur(8px);
}

.ismo-badge-emerald {
    color: #A7F3D0;
    background: rgba(16, 185, 129, 0.12);
    border-color: rgba(16, 185, 129, 0.3);
}

.ismo-badge-cyan {
    color: #BAE6FD;
    background: rgba(56, 189, 248, 0.12);
    border-color: rgba(56, 189, 248, 0.3);
}

.ismo-subtitle {
    margin: 0;
    font-size: 0.88rem;
    color: #94A3B8;
    line-height: 1.5;
}

/* --- Welcome Card (Empty State) --- */
.ismo-welcome-card {
    background: rgba(30, 41, 59, 0.50);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 16px;
    padding: 1.65rem 1.85rem;
    margin: 0.75rem 0 1.25rem 0;
    box-shadow: 0 12px 32px rgba(2, 6, 23, 0.35);
}

.ismo-welcome-title {
    font-family: 'Plus Jakarta Sans', 'Inter', sans-serif !important;
    font-size: 1.2rem;
    font-weight: 700;
    color: #F8FAFC;
    margin: 0 0 0.45rem 0;
}

.ismo-welcome-desc {
    font-size: 0.91rem;
    color: #CBD5E1;
    line-height: 1.6;
    margin: 0 0 1rem 0;
}

.ismo-welcome-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
}

.ismo-welcome-tag {
    font-size: 0.75rem;
    font-weight: 500;
    color: #94A3B8;
    background: rgba(15, 23, 42, 0.7);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 8px;
    padding: 0.28rem 0.6rem;
}

.ismo-quick-label {
    font-size: 0.78rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #64748B;
    margin: 0.2rem 0 0.6rem 0.1rem;
}

/* Quick Question Cards in Main Area */
.stMain .stButton > button {
    background: rgba(30, 41, 59, 0.55) !important;
    backdrop-filter: blur(10px);
    border: 1px solid rgba(148, 163, 184, 0.16) !important;
    border-radius: 12px !important;
    color: #E2E8F0 !important;
    text-align: left !important;
    justify-content: flex-start !important;
    padding: 0.85rem 1rem !important;
    font-size: 0.88rem !important;
    font-weight: 500 !important;
    line-height: 1.45 !important;
    min-height: 3.6rem !important;
    transition: all 0.2s ease !important;
}

.stMain .stButton > button:hover {
    background: rgba(16, 185, 129, 0.10) !important;
    border-color: rgba(16, 185, 129, 0.55) !important;
    color: #F8FAFC !important;
    transform: translateY(-1px);
    box-shadow: 0 6px 20px rgba(16, 185, 129, 0.12) !important;
}

/* --- Sidebar Styling --- */
section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0D1425 0%, #0A101E 100%) !important;
    border-right: 1px solid rgba(148, 163, 184, 0.12) !important;
}

section[data-testid="stSidebar"] > div:first-child {
    padding-top: 1.25rem !important;
}

.sidebar-brand {
    font-family: 'Plus Jakarta Sans', 'Inter', sans-serif;
    font-size: 0.95rem;
    font-weight: 700;
    color: #F8FAFC;
    letter-spacing: -0.01em;
    margin-bottom: 0.65rem;
}

.sidebar-section-label {
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748B;
    margin: 0.9rem 0 0.5rem 0;
}

/* Status Pill */
.status-card {
    background: rgba(30, 41, 59, 0.45);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 12px;
    padding: 0.75rem 0.85rem;
    margin-bottom: 0.5rem;
}

.status-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    padding: 0.25rem 0.65rem;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 600;
    letter-spacing: 0.01em;
}

.status-pill-online {
    color: #A7F3D0;
    background: rgba(16, 185, 129, 0.14);
    border: 1px solid rgba(16, 185, 129, 0.35);
}

.status-pill-offline {
    color: #FECACA;
    background: rgba(239, 68, 68, 0.14);
    border: 1px solid rgba(239, 68, 68, 0.35);
}

.status-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    display: inline-block;
}

.status-dot-online {
    background-color: #10B981;
    box-shadow: 0 0 8px #10B981, 0 0 14px rgba(16, 185, 129, 0.65);
}

.status-dot-offline {
    background-color: #EF4444;
    box-shadow: 0 0 8px #EF4444;
}

.status-meta {
    margin-top: 0.5rem;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.7rem;
    color: #94A3B8;
    word-break: break-all;
    line-height: 1.45;
}

.status-error-detail {
    margin-top: 0.3rem;
    font-size: 0.72rem;
    color: #FCA5A5;
    line-height: 1.4;
}

/* Sidebar CQ Buttons (Left-aligned, smooth hover) */
section[data-testid="stSidebar"] .stButton > button {
    background: rgba(30, 41, 59, 0.42) !important;
    border: 1px solid rgba(148, 163, 184, 0.13) !important;
    border-radius: 10px !important;
    color: #CBD5E1 !important;
    text-align: left !important;
    justify-content: flex-start !important;
    padding: 0.65rem 0.85rem !important;
    font-size: 0.81rem !important;
    font-weight: 500 !important;
    line-height: 1.4 !important;
    transition: all 0.18s ease !important;
}

section[data-testid="stSidebar"] .stButton > button p {
    text-align: left !important;
    margin: 0 !important;
}

section[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(56, 189, 248, 0.10) !important;
    border-color: rgba(56, 189, 248, 0.55) !important;
    color: #F8FAFC !important;
    transform: translateX(2px);
}

/* Sidebar Reset Button (Secondary Outline) */
section[data-testid="stSidebar"] div:has(.reset-btn-anchor) + div .stButton > button {
    background: transparent !important;
    border: 1px solid rgba(148, 163, 184, 0.28) !important;
    color: #94A3B8 !important;
    justify-content: center !important;
    text-align: center !important;
    font-weight: 600 !important;
    margin-top: 0.35rem !important;
}

section[data-testid="stSidebar"] div:has(.reset-btn-anchor) + div .stButton > button p {
    text-align: center !important;
}

section[data-testid="stSidebar"] div:has(.reset-btn-anchor) + div .stButton > button:hover {
    background: rgba(239, 68, 68, 0.10) !important;
    border-color: rgba(248, 113, 113, 0.55) !important;
    color: #FECACA !important;
    transform: none !important;
}

/* --- Chat Bubbles (Glassmorphism User vs Assistant) --- */
[data-testid="stChatMessage"] {
    background: rgba(30, 41, 59, 0.55) !important;
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border: 1px solid rgba(148, 163, 184, 0.15) !important;
    border-radius: 14px !important;
    padding: 1rem 1.25rem !important;
    margin-bottom: 0.9rem !important;
    gap: 0.9rem !important;
    box-shadow: 0 4px 18px rgba(2, 6, 23, 0.25);
}

[data-testid="stChatMessage"]:has(.msg-role-user) {
    background: linear-gradient(135deg, rgba(30, 58, 138, 0.34) 0%, rgba(15, 23, 42, 0.65) 100%) !important;
    border: 1px solid rgba(56, 189, 248, 0.26) !important;
}

[data-testid="stChatMessage"]:has(.msg-role-assistant) {
    background: rgba(30, 41, 59, 0.55) !important;
    border: 1px solid rgba(148, 163, 184, 0.15) !important;
}

/* Hidden role marker elements */
.msg-role-user,
.msg-role-assistant,
.reset-btn-anchor {
    display: none;
}

/* Avatar Styling */
[data-testid="stChatMessageAvatarCustom"] {
    border-radius: 10px !important;
    border: 1px solid rgba(148, 163, 184, 0.22) !important;
    background: rgba(15, 23, 42, 0.85) !important;
}

[data-testid="stChatMessage"]:has(.msg-role-user) [data-testid="stChatMessageAvatarCustom"] {
    background: rgba(56, 189, 248, 0.16) !important;
    border-color: rgba(56, 189, 248, 0.35) !important;
    color: #38BDF8 !important;
}

[data-testid="stChatMessage"]:has(.msg-role-assistant) [data-testid="stChatMessageAvatarCustom"] {
    background: rgba(16, 185, 129, 0.16) !important;
    border-color: rgba(16, 185, 129, 0.35) !important;
    color: #10B981 !important;
}

/* Inline Code in Chat */
[data-testid="stChatMessage"] code {
    font-family: 'JetBrains Mono', monospace !important;
    font-size: 0.84em !important;
    background: rgba(15, 23, 42, 0.78) !important;
    color: #7DD3FC !important;
    padding: 0.15rem 0.4rem !important;
    border-radius: 6px !important;
    border: 1px solid rgba(148, 163, 184, 0.14);
}

/* --- Markdown Tables Inside Assistant Replies --- */
[data-testid="stChatMessage"] table {
    width: 100%;
    border-collapse: separate !important;
    border-spacing: 0 !important;
    margin: 0.85rem 0 !important;
    font-size: 0.86rem !important;
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    border-radius: 10px !important;
    overflow: hidden !important;
    background: rgba(15, 23, 42, 0.55) !important;
}

[data-testid="stChatMessage"] thead th {
    background: rgba(16, 185, 129, 0.12) !important;
    color: #E2E8F0 !important;
    font-weight: 600 !important;
    text-align: left !important;
    padding: 0.65rem 0.85rem !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.10) !important;
    border-right: 1px solid rgba(255, 255, 255, 0.06) !important;
}

[data-testid="stChatMessage"] tbody td {
    padding: 0.58rem 0.85rem !important;
    color: #CBD5E1 !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.06) !important;
    border-right: 1px solid rgba(255, 255, 255, 0.05) !important;
}

[data-testid="stChatMessage"] tbody tr:nth-child(even) {
    background: rgba(255, 255, 255, 0.025) !important;
}

[data-testid="stChatMessage"] tbody tr:hover {
    background: rgba(56, 189, 248, 0.08) !important;
}

[data-testid="stChatMessage"] tbody tr:last-child td {
    border-bottom: none !important;
}

[data-testid="stChatMessage"] th:last-child,
[data-testid="stChatMessage"] td:last-child {
    border-right: none !important;
}

/* --- Tool Details Expander --- */
[data-testid="stExpander"] {
    background: rgba(15, 23, 42, 0.55) !important;
    border: 1px solid rgba(148, 163, 184, 0.16) !important;
    border-radius: 10px !important;
    margin-top: 0.65rem !important;
}

[data-testid="stExpander"] summary {
    font-size: 0.82rem !important;
    font-weight: 600 !important;
    color: #94A3B8 !important;
}

[data-testid="stExpander"] summary:hover {
    color: #38BDF8 !important;
}

/* --- Chat Input Dock --- */
[data-testid="stBottom"] {
    background: linear-gradient(180deg, rgba(11, 17, 32, 0) 0%, rgba(11, 17, 32, 0.92) 35%, #0B1120 100%) !important;
    padding-top: 0.75rem !important;
}

[data-testid="stBottomBlockContainer"] {
    max-width: 1020px !important;
    padding-bottom: 1rem !important;
}

[data-testid="stChatInput"] {
    background: rgba(15, 23, 42, 0.85) !important;
    backdrop-filter: blur(12px);
    border: 1px solid rgba(148, 163, 184, 0.22) !important;
    border-radius: 14px !important;
    transition: border-color 0.2s ease, box-shadow 0.2s ease !important;
}

[data-testid="stChatInput"]:focus-within {
    border-color: #10B981 !important;
    box-shadow: 0 0 0 2px rgba(16, 185, 129, 0.22), 0 8px 24px rgba(2, 6, 23, 0.45) !important;
}

[data-testid="stChatInput"] textarea {
    color: #F8FAFC !important;
    font-size: 0.92rem !important;
}

[data-testid="stChatInput"] textarea::placeholder {
    color: #64748B !important;
}

/* Subtle Dividers */
hr {
    border-color: rgba(148, 163, 184, 0.14) !important;
}
</style>
"""


# ==============================================================================
# TIPE DATA
# ==============================================================================

class ChatMessage(TypedDict, total=False):
    """Struktur pesan yang disimpan di st.session_state.messages."""

    role: str
    content: str
    tool_used: Optional[str]
    tool_args: Optional[Dict[str, Any]]
    raw_result: Any
    is_error: bool


@dataclass(frozen=True)
class HealthStatus:
    """Representasi status koneksi ke Backend FastAPI."""

    is_healthy: bool
    message: str
    triples_loaded: Optional[int] = None


@dataclass(frozen=True)
class ChatAPIResponse:
    """Representasi terstruktur dari respons POST /chat."""

    answer: str
    tool_used: Optional[str] = None
    tool_args: Optional[Dict[str, Any]] = None
    raw_result: Any = None
    error: Optional[str] = None


# ==============================================================================
# KLIEN API BACKEND FASTAPI
# ==============================================================================

def check_backend_health(base_url: str = BACKEND_URL) -> HealthStatus:
    """
    Mengecek status kesehatan Backend FastAPI melalui endpoint GET /health.
    """
    health_url = f"{base_url}/health"
    try:
        response = requests.get(health_url, timeout=HEALTH_TIMEOUT_SECONDS)
        if response.status_code != 200:
            return HealthStatus(False, f"HTTP {response.status_code} dari backend")

        payload = response.json()
        if isinstance(payload, dict) and payload.get("status") == "ok":
            triples = payload.get("triples_loaded")
            triples_int = int(triples) if isinstance(triples, int) else None
            return HealthStatus(True, "Backend Online", triples_loaded=triples_int)
        return HealthStatus(False, f"Respons tidak terduga: {payload}")

    except requests.exceptions.ConnectionError:
        return HealthStatus(False, f"Tidak dapat terhubung ke {base_url}")
    except requests.exceptions.Timeout:
        return HealthStatus(False, "Koneksi melebihi batas waktu (timeout)")
    except ValueError:
        return HealthStatus(False, "Respons /health bukan JSON valid")
    except requests.exceptions.RequestException as exc:
        return HealthStatus(False, f"Gagal memeriksa status: {exc}")


def build_chat_history(messages: List[ChatMessage]) -> List[Dict[str, str]]:
    """
    Mengonversi riwayat pesan Streamlit menjadi format chat_history sesuai
    kontrak API Backend (hanya role & content, tanpa pesan error).
    """
    history: List[Dict[str, str]] = []
    for msg in messages:
        if msg.get("is_error"):
            continue
        role = msg.get("role")
        content = msg.get("content")
        if role in {"user", "assistant"} and isinstance(content, str):
            history.append({"role": role, "content": content})
    return history


def _extract_error_detail(response: requests.Response) -> str:
    """Mengambil pesan error yang informatif dari body respons HTTP non-200."""
    try:
        data = response.json()
        if isinstance(data, dict):
            detail = data.get("detail") or data.get("message") or data.get("error")
            if detail:
                return str(detail)
    except ValueError:
        pass
    text = response.text.strip()
    return text[:300] if text else response.reason or "Kesalahan tidak diketahui"


def send_chat_message(
    message: str,
    chat_history: List[Dict[str, str]],
    base_url: str = BACKEND_URL,
) -> ChatAPIResponse:
    """
    Mengirim pesan pengguna dan riwayat percakapan ke endpoint POST /chat.
    Menangani error jaringan, timeout, dan status HTTP != 200 secara aman.
    """
    chat_url = f"{base_url}/chat"
    payload = {
        "message": message,
        "chat_history": chat_history,
    }

    try:
        response = requests.post(
            chat_url,
            json=payload,
            timeout=CHAT_TIMEOUT_SECONDS,
        )
    except requests.exceptions.ConnectionError:
        return ChatAPIResponse(
            answer="",
            error=(
                f"Tidak dapat terhubung ke Backend FastAPI di `{base_url}`. "
                "Pastikan server backend sedang berjalan."
            ),
        )
    except requests.exceptions.Timeout:
        return ChatAPIResponse(
            answer="",
            error=(
                "Permintaan ke Backend FastAPI melebihi batas waktu (timeout). "
                "Silakan coba lagi beberapa saat."
            ),
        )
    except requests.exceptions.RequestException as exc:
        return ChatAPIResponse(
            answer="",
            error=f"Terjadi kesalahan jaringan saat menghubungi backend: {exc}",
        )

    if response.status_code != 200:
        detail = _extract_error_detail(response)
        return ChatAPIResponse(
            answer="",
            error=f"Backend mengembalikan error (HTTP {response.status_code}): {detail}",
        )

    try:
        data = response.json()
    except ValueError:
        return ChatAPIResponse(
            answer="",
            error="Respons dari Backend FastAPI bukan format JSON yang valid.",
        )

    if not isinstance(data, dict) or "answer" not in data:
        return ChatAPIResponse(
            answer="",
            error="Format respons dari Backend FastAPI tidak sesuai kontrak API (`answer` tidak ditemukan).",
        )

    return ChatAPIResponse(
        answer=str(data.get("answer") or ""),
        tool_used=data.get("tool_used"),
        tool_args=data.get("tool_args"),
        raw_result=data.get("raw_result"),
    )


# ==============================================================================
# KOMPONEN UI STREAMLIT
# ==============================================================================

def init_session_state() -> None:
    """Inisialisasi state percakapan di st.session_state."""
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None


def inject_custom_css() -> None:
    """Menyuntikkan tema Dark Fintech / Glassmorphism CSS."""
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)


def render_header() -> None:
    """Menampilkan header compact bergaya fintech dengan badge ontologi."""
    st.markdown(
        """
        <div class="ismo-header">
            <div class="ismo-header-top">
                <h1 class="ismo-title">ISMO Assistant</h1>
                <div class="ismo-badges">
                    <span class="ismo-badge ismo-badge-emerald">Ontologi ISMO</span>
                    <span class="ismo-badge ismo-badge-cyan">BEI &amp; OJK Knowledge Graph</span>
                </div>
            </div>
            <p class="ismo-subtitle">
                Asisten tanya-jawab pasar modal Indonesia berbasis <strong>Ontologi Pasar Modal Indonesia (BEI &amp; OJK)</strong>
                dengan transparansi query SPARQL.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_welcome_state() -> None:
    """Menampilkan Welcome Card + 4 kartu pertanyaan cepat (grid 2 kolom) saat chat kosong."""
    st.markdown(
        """
        <div class="ismo-welcome-card">
            <div class="ismo-welcome-title">Eksplorasi Data Pasar Modal Indonesia Secara Terverifikasi</div>
            <p class="ismo-welcome-desc">
                Ajukan pertanyaan mengenai status syariah <strong>DES OJK</strong>, profil emiten &amp; papan pencatatan,
                <strong>Notasi Khusus BEI</strong>, mekanisme <em>Full Call Auction</em> (FCA), jadwal dividen,
                maupun konsep edukasi umum seputar persahaman.
            </p>
            <div class="ismo-welcome-tags">
                <span class="ismo-welcome-tag">DES OJK Syariah</span>
                <span class="ismo-welcome-tag">Notasi Khusus &amp; FCA</span>
                <span class="ismo-welcome-tag">Jadwal Dividen</span>
                <span class="ismo-welcome-tag">ARA / ARB &amp; Pre-Opening</span>
            </div>
        </div>
        <div class="ismo-quick-label">Pertanyaan Cepat</div>
        """,
        unsafe_allow_html=True,
    )

    cols = st.columns(2, gap="medium")
    for idx, (label, question) in enumerate(WELCOME_QUICK_CARDS):
        with cols[idx % 2]:
            btn_text = f"{label}\n{question}"
            if st.button(btn_text, key=f"welcome_cq_{idx}", use_container_width=True):
                st.session_state.pending_prompt = question
                st.rerun()


def render_sidebar() -> None:
    """Menampilkan sidebar dengan status pill minimalis, daftar CQs rata kiri, dan reset."""
    with st.sidebar:
        st.markdown('<div class="sidebar-brand">ISMO Control Panel</div>', unsafe_allow_html=True)

        # 1. Status Koneksi Backend (Minimalist Pill)
        health = check_backend_health(BACKEND_URL)
        safe_url = html.escape(BACKEND_URL)

        if health.is_healthy:
            triples_line = (
                f"<br/>Graf aktif: {health.triples_loaded:,} triples".replace(",", ".")
                if health.triples_loaded is not None
                else ""
            )
            status_html = f"""
            <div class="status-card">
                <span class="status-pill status-pill-online">
                    <span class="status-dot status-dot-online"></span>
                    Backend Online
                </span>
                <div class="status-meta">{safe_url}{triples_line}</div>
            </div>
            """
        else:
            safe_err = html.escape(health.message)
            status_html = f"""
            <div class="status-card">
                <span class="status-pill status-pill-offline">
                    <span class="status-dot status-dot-offline"></span>
                    Backend Offline
                </span>
                <div class="status-meta">{safe_url}</div>
                <div class="status-error-detail">{safe_err}</div>
            </div>
            """
        st.markdown(status_html, unsafe_allow_html=True)

        # 2. Daftar Contoh Pertanyaan (CQs)
        st.markdown('<div class="sidebar-section-label">Contoh Pertanyaan (CQs)</div>', unsafe_allow_html=True)
        for idx, question in enumerate(SAMPLE_COMPETENCY_QUESTIONS):
            if st.button(question, key=f"cq_btn_{idx}", use_container_width=True):
                st.session_state.pending_prompt = question

        st.divider()

        # 3. Tombol Reset Percakapan di bagian bawah sidebar
        st.markdown('<span class="reset-btn-anchor"></span>', unsafe_allow_html=True)
        if st.button("Reset Percakapan", type="secondary", use_container_width=True):
            st.session_state.messages = []
            st.session_state.pending_prompt = None
            st.rerun()


def render_tool_details(
    tool_used: Optional[str],
    tool_args: Optional[Dict[str, Any]],
    raw_result: Any,
) -> None:
    """
    Menampilkan expander transparansi tool calling di bawah jawaban assistant
    apabila tool_used tidak null.
    """
    if not tool_used:
        return

def _avatar_for_role(role: str) -> str:
    """Mengembalikan avatar minimalis sesuai peran pesan."""
    return USER_AVATAR if role == "user" else ASSISTANT_AVATAR


def render_message_history(messages: List[ChatMessage]) -> None:
    """Merender seluruh riwayat pesan yang tersimpan di session_state."""
    for msg in messages:
        role = msg.get("role", "assistant")
        content = msg.get("content", "")
        with st.chat_message(role, avatar=_avatar_for_role(role)):
            st.markdown(f'<span class="msg-role-{role}"></span>', unsafe_allow_html=True)
            if msg.get("is_error"):
                st.error(content)
            else:
                st.markdown(content)
                if role == "assistant":
                    render_tool_details(
                        tool_used=msg.get("tool_used"),
                        tool_args=msg.get("tool_args"),
                        raw_result=msg.get("raw_result"),
                    )


def handle_user_prompt(prompt: str) -> None:
    """Memproses pertanyaan baru dari user, mengirim ke FastAPI, dan merender respons."""
    cleaned_prompt = prompt.strip()
    if not cleaned_prompt:
        return

    # Bangun chat_history dari pesan sebelumnya sebelum menambahkan pesan user terbaru
    chat_history = build_chat_history(st.session_state.messages)

    # Tampilkan & simpan pesan user
    user_msg: ChatMessage = {"role": "user", "content": cleaned_prompt}
    st.session_state.messages.append(user_msg)
    with st.chat_message("user", avatar=USER_AVATAR):
        st.markdown('<span class="msg-role-user"></span>', unsafe_allow_html=True)
        st.markdown(cleaned_prompt)

    # Panggil backend FastAPI dengan spinner di dalam chat bubble assistant
    with st.chat_message("assistant", avatar=ASSISTANT_AVATAR):
        st.markdown('<span class="msg-role-assistant"></span>', unsafe_allow_html=True)
        with st.spinner("Mencari di Ontologi ISMO..."):
            api_resp = send_chat_message(
                message=cleaned_prompt,
                chat_history=chat_history,
                base_url=BACKEND_URL,
            )

        if api_resp.error:
            st.error(api_resp.error)
            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": api_resp.error,
                    "is_error": True,
                }
            )
        else:
            st.markdown(api_resp.answer)
            render_tool_details(
                tool_used=api_resp.tool_used,
                tool_args=api_resp.tool_args,
                raw_result=api_resp.raw_result,
            )
            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": api_resp.answer,
                    "tool_used": api_resp.tool_used,
                    "tool_args": api_resp.tool_args,
                    "raw_result": api_resp.raw_result,
                    "is_error": False,
                }
            )


# ==============================================================================
# ENTRYPOINT APLIKASI
# ==============================================================================

def main() -> None:
    st.set_page_config(
        page_title="ISMO Assistant",
        page_icon=":material/monitoring:",
        layout="wide",
    )

    init_session_state()
    inject_custom_css()
    render_sidebar()
    render_header()

    # Input chat dari pengguna
    typed_prompt = st.chat_input("Tanyakan sesuatu tentang saham BEI/OJK...")

    # Tampilkan Welcome Card hanya jika percakapan kosong dan tidak sedang mengirim prompt
    if not st.session_state.messages and not st.session_state.pending_prompt and not typed_prompt:
        render_welcome_state()

    render_message_history(st.session_state.messages)

    # Prioritaskan prompt dari input langsung, atau dari tombol CQ (sidebar / welcome card)
    active_prompt: Optional[str] = None
    if typed_prompt:
        active_prompt = typed_prompt
        st.session_state.pending_prompt = None
    elif st.session_state.pending_prompt:
        active_prompt = st.session_state.pending_prompt
        st.session_state.pending_prompt = None

    if active_prompt:
        handle_user_prompt(active_prompt)


if __name__ == "__main__":
    main()
