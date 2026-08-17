from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")

app = FastAPI(title="AIVISH Interactive RAG")
app.mount("/static", StaticFiles(directory=BASE_DIR), name="static")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    history: list[ChatMessage] = Field(default_factory=list)
    filters: dict[str, str] = Field(default_factory=dict)


class Source(BaseModel):
    title: str
    section: str | None = None
    url: str | None = None
    score: float | None = None
    excerpt: str | None = None


class ChatResponse(BaseModel):
    answer: str
    sources: list[Source]
    confidence: str
    related_questions: list[str]


def retrieve_context(query: str, filters: dict[str, str]) -> tuple[str, list[Source]]:
    """Replace this adapter with the existing vector/keyword retriever.

    It deliberately returns no fabricated sources. A production adapter should
    return text plus source metadata from the indexed AEM/ServiceNow corpus.
    """
    return "", []


def build_prompt(request: ChatRequest, context: str) -> str:
    history = "\n".join(f"{m.role}: {m.content}" for m in request.history[-8:])
    return f"""You are AIVISH, a read-only AEM and ServiceNow knowledge assistant.
Answer using only the supplied retrieved context. Do not invent procedures,
record numbers, sources, or citations. If the context is empty or insufficient,
say that no approved internal source was found and suggest what detail is needed.
Use concise headings and numbered steps for procedures.

Conversation:
{history}

Retrieved context:
{context or '[No retrieved context]'}

Question:
{request.message}
"""


async def generate_answer(prompt: str) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.1},
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(f"{OLLAMA_URL}/api/generate", json=payload)
            response.raise_for_status()
            return response.json().get("response", "").strip()
    except (httpx.HTTPError, ValueError):
        return "I could not reach the local RAG model. Please confirm that Ollama is running and try again."


@app.get("/")
def index() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": OLLAMA_MODEL}


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    context, sources = retrieve_context(request.message, request.filters)
    answer = await generate_answer(build_prompt(request, context))
    confidence = "high" if len(sources) >= 2 else "medium" if sources else "low"
    related = [
        "Show the relevant source sections",
        "What prerequisites should I check?",
        "What should I do if this procedure fails?",
    ]
    return ChatResponse(
        answer=answer,
        sources=sources,
        confidence=confidence,
        related_questions=related,
    )


@app.post("/api/feedback")
async def feedback(payload: dict[str, Any]) -> dict[str, str]:
    if payload.get("rating") not in {"helpful", "not_helpful"}:
        raise HTTPException(status_code=400, detail="rating must be helpful or not_helpful")
    return {"status": "recorded"}
