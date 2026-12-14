"""
ISMO Assistant - Streamlit Frontend
===================================
Antarmuka chatbot berbasis Streamlit untuk sistem ISMO
(Indonesian Stock Market Ontology) Chatbot.

Seluruh pertanyaan dikirim ke Backend FastAPI (default: http://localhost:8000,
dapat dikonfigurasi melalui environment variable BACKEND_URL).

Cara menjalankan:
    streamlit run Chatbot/frontend/app.py
"""

from __future__ import annotations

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

SAMPLE_COMPETENCY_QUESTIONS: List[str] = [
    "Saham syariah apa saja yang kena notasi khusus?",
    "Kapan jadwal dividen BBCA?",
    "Saham apa saja yang masuk Papan Pemantauan Khusus?",
    "Apakah saham BRIS dan BBRI termasuk saham syariah DES OJK?",
    "Apa arti notasi khusus E, L, dan X di BEI?",
]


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

def check_backend_health(base_url: str = BACKEND_URL) -> Tuple[bool, str]:
    """
    Mengecek status kesehatan Backend FastAPI melalui endpoint GET /health.

    Returns:
        Tuple (is_healthy, status_message).
    """
    health_url = f"{base_url}/health"
    try:
        response = requests.get(health_url, timeout=HEALTH_TIMEOUT_SECONDS)
        if response.status_code != 200:
            return False, f"HTTP {response.status_code} dari backend"

        payload = response.json()
        if isinstance(payload, dict) and payload.get("status") == "ok":
            return True, "Terhubung ke Backend FastAPI"
        return False, f"Respons tidak terduga: {payload}"

    except requests.exceptions.ConnectionError:
        return False, f"Tidak dapat terhubung ke {base_url}"
    except requests.exceptions.Timeout:
        return False, "Koneksi ke backend melebihi batas waktu (timeout)"
    except ValueError:
        return False, "Respons /health bukan format JSON yang valid"
    except requests.exceptions.RequestException as exc:
        return False, f"Gagal memeriksa status backend: {exc}"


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


def render_header() -> None:
    """Menampilkan header utama aplikasi."""
    st.title("ISMO Assistant")
    st.caption(
        "Asisten tanya-jawab pasar modal Indonesia yang jawabannya bersumber dari "
        "**Ontologi Pasar Modal Indonesia (BEI & OJK)**."
    )
    st.divider()


def render_sidebar() -> None:
    """Menampilkan sidebar berisi status backend, contoh pertanyaan (CQs), dan tombol reset."""
    with st.sidebar:
        st.header("Status & Kontrol")

        # 1. Status Koneksi Backend FastAPI
        is_healthy, status_msg = check_backend_health(BACKEND_URL)
        if is_healthy:
            st.success(f"Backend Aktif: {status_msg}")
        else:
            st.error(f"Backend Tidak Aktif: {status_msg}")
        st.caption(f"Endpoint: `{BACKEND_URL}`")

        st.divider()

        # 2. Daftar Contoh Pertanyaan (Competency Questions)
        st.subheader("Contoh Pertanyaan (CQs)")
        st.caption("Klik salah satu pertanyaan di bawah untuk langsung mengirimnya:")
        for idx, question in enumerate(SAMPLE_COMPETENCY_QUESTIONS):
            if st.button(question, key=f"cq_btn_{idx}", use_container_width=True):
                st.session_state.pending_prompt = question

        st.divider()

        # 3. Tombol Reset Percakapan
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

    with st.expander("Detail Tool & Data Ontologi", expanded=False):
        st.markdown(f"**Tool yang Digunakan:** `{tool_used}`")

        st.markdown("**Argumen Tool:**")
        if tool_args is not None:
            st.json(tool_args)
        else:
            st.caption("Tidak ada argumen (`null`).")

        st.markdown("**Data Mentah Ontologi (`raw_result`):**")
        if raw_result is None:
            st.caption("Tidak ada data mentah (`null`).")
        elif isinstance(raw_result, list) and len(raw_result) > 0 and all(
            isinstance(item, dict) for item in raw_result
        ):
            df = pd.DataFrame(raw_result)
            st.dataframe(df, use_container_width=True, hide_index=True)
        elif isinstance(raw_result, list) and len(raw_result) == 0:
            st.info("Query ontologi berhasil dijalankan, tetapi tidak mengembalikan baris data (kosong).")
        elif isinstance(raw_result, (dict, list)):
            st.json(raw_result)
        else:
            st.code(str(raw_result))


def render_message_history(messages: List[ChatMessage]) -> None:
    """Merender seluruh riwayat pesan yang tersimpan di session_state."""
    for msg in messages:
        role = msg.get("role", "assistant")
        content = msg.get("content", "")
        with st.chat_message(role):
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
    with st.chat_message("user"):
        st.markdown(cleaned_prompt)

    # Panggil backend FastAPI dengan spinner di dalam chat bubble assistant
    with st.chat_message("assistant"):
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
        page_icon="📈",
        layout="wide",
    )

    init_session_state()
    render_sidebar()
    render_header()

    # Tampilkan pesan sambutan ringan jika belum ada percakapan
    if not st.session_state.messages and not st.session_state.pending_prompt:
        st.info(
            "Selamat datang di **ISMO Assistant**. Ajukan pertanyaan mengenai saham BEI, "
            "Daftar Efek Syariah (DES OJK), notasi khusus, papan pencatatan, atau jadwal dividen, "
            "atau pilih contoh pertanyaan di sidebar."
        )

    render_message_history(st.session_state.messages)

    # Input chat dari pengguna
    typed_prompt = st.chat_input("Tanyakan sesuatu tentang saham BEI/OJK...")

    # Prioritaskan prompt dari input langsung, atau dari tombol CQ di sidebar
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
