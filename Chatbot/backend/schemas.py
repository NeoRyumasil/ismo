"""
Pydantic Schemas untuk API Backend ISMO Chatbot.
Memastikan kontrak Request & Response sesuai dengan Frontend Streamlit.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Respons endpoint GET /health."""

    status: str = Field(default="ok", description="Status kesehatan server backend.")
    triples_loaded: int = Field(..., ge=0, description="Jumlah triple RDF yang dimuat di memori.")


class ChatHistoryItem(BaseModel):
    """Satu item pesan dalam riwayat percakapan."""

    role: Literal["user", "assistant"] = Field(..., description="Peran pengirim pesan.")
    content: str = Field(..., description="Isi pesan teks.")


class ChatRequest(BaseModel):
    """Payload permintaan endpoint POST /chat."""

    message: str = Field(..., min_length=1, description="Pertanyaan terbaru dari pengguna.")
    chat_history: List[ChatHistoryItem] = Field(
        default_factory=list,
        description="Riwayat percakapan sebelumnya antara user dan assistant.",
    )


class ChatResponse(BaseModel):
    """Payload respons endpoint POST /chat."""

    answer: str = Field(..., description="Jawaban akhir dalam format Markdown (Bahasa Indonesia).")
    tool_used: Optional[str] = Field(
        default=None,
        description="Nama tool SPARQL yang digunakan, atau null jika dijawab tanpa tool.",
    )
    tool_args: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Argumen yang diteruskan ke tool, atau null.",
    )
    raw_result: Any = Field(
        default=None,
        description="Hasil mentah query SPARQL (list/object) atau null.",
    )
