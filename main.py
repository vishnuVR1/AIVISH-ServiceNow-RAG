"""
AIVISH - Local ServiceNow + AEM Knowledge RAG Backend
=======================================================
FastAPI backend that:
  1. Pulls incidents from a ServiceNow instance via the Table API.
  2. Ingests AEM documents (PDF, DOCX, TXT, MD) from a local folder.
  3. Embeds both incidents and documents locally using SentenceTransformers.
  4. Indexes everything in one FAISS vector store, tagged by source type.
  5. Retrieves the most relevant context (incidents + docs) for a query.
  6. Generates a grounded answer using a local LLM (via Ollama).

Run:
    python -m uvicorn main:app --reload --port 8000

Env vars (see .env.example):
    SN_INSTANCE, SN_USERNAME, SN_PASSWORD
    OLLAMA_MODEL, OLLAMA_URL
"""

import os
import pickle
from pathlib import Path
from datetime import datetime, timedelta

import requests
import numpy as np
import faiss
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

from pypdf import PdfReader
import docx

load_dotenv()

SN_INSTANCE = os.getenv("SN_INSTANCE", "")
SN_USERNAME = os.getenv("SN_USERNAME", "")
SN_PASSWORD = os.getenv("SN_PASSWORD", "")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")

DATA_DIR = Path("./aivish_data")
DATA_DIR.mkdir(exist_ok=True)
DOCS_DIR = Path("./aem_docs")
DOCS_DIR.mkdir(exist_ok=True)

INDEX_PATH = DATA_DIR / "faiss.index"
META_PATH = DATA_DIR / "meta.pkl"

EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
embedder = SentenceTransformer(EMBED_MODEL_NAME)
EMBED_DIM = embedder.get_sentence_embedding_dimension()

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150

app = FastAPI(title="AIVISH RAG Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    query: str
    top_k: int = 6


class SyncRequest(BaseModel):
    limit: int = 200
    days_back: int = 90


class IngestDocsRequest(BaseModel):
    folder: str = str(DOCS_DIR)


class VectorStore:
    def __init__(self):
        self.index = None
        self.metadata = []
        self._load()

    def _load(self):
        if INDEX_PATH.exists() and META_PATH.exists():
            self.index = faiss.read_index(str(INDEX_PATH))
            with open(META_PATH, "rb") as f:
                self.metadata = pickle.load(f)
        else:
            self.index = faiss.IndexFlatIP(EMBED_DIM)
            self.metadata = []

    def save(self):
        faiss.write_index(self.index, str(INDEX_PATH))
        with open(META_PATH, "wb") as f:
            pickle.dump(self.metadata, f)

    def add(self, vectors, meta_list):
        self.index.add(vectors)
        self.metadata.extend(meta_list)
        self.save()

    def replace_by_type(self, source_type, vectors, meta_list):
        keep_vectors = []
        keep_meta = []
        if self.index.ntotal > 0:
            all_vectors = self.index.reconstruct_n(0, self.index.ntotal)
            for i, m in enumerate(self.metadata):
                if m.get("_type") != source_type:
                    keep_vectors.append(all_vectors[i])
                    keep_meta.append(m)

        self.index = faiss.IndexFlatIP(EMBED_DIM)
        if keep_vectors:
            self.index.add(np.array(keep_vectors).astype("float32"))
        if len(vectors) > 0:
            self.index.add(vectors)

        self.metadata = keep_meta + meta_list
        self.save()

    def search(self, query_vector, top_k=6):
        if self.index.ntotal == 0:
            return []
        scores, ids = self.index.search(query_vector, top_k)
        results = []
        for score, idx in zip(scores[0], ids[0]):
            if idx == -1 or idx >= len(self.metadata):
                continue
            item = dict(self.metadata[idx])
            item["_score"] = float(score)
            results.append(item)
        return results

    def count(self):
        return self.index.ntotal if self.index else 0

    def count_by_type(self, source_type):
        return sum(1 for m in self.metadata if m.get("_type") == source_type)


store = VectorStore()


def normalize(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1e-9
    return vectors / norms


def embed_texts(texts):
    vecs = embedder.encode(texts, convert_to_numpy=True, show_progress_bar=False)
    return normalize(vecs.astype("float32"))


def incident_to_text(inc):
    return (
        "Incident " + str(inc.get("number")) + ": " + str(inc.get("short_description", "")) + ". "
        "Description: " + str(inc.get("description", "")) + ". "
        "State: " + str(inc.get("state", "")) + ". Priority: " + str(inc.get("priority", "")) + ". "
        "Assigned to: " + str(inc.get("assigned_to", "")) + ". "
        "Category: " + str(inc.get("category", "")) + ". "
        "Resolution notes: " + str(inc.get("close_notes", "")) + "."
    )


def fetch_servicenow_incidents(limit=200, days_back=90):
    if not (SN_INSTANCE and SN_USERNAME and SN_PASSWORD):
        raise RuntimeError(
            "ServiceNow credentials missing. Set SN_INSTANCE, SN_USERNAME, SN_PASSWORD in .env"
        )

    since = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y-%m-%d %H:%M:%S")
    url = "https://" + SN_INSTANCE + "/api/now/table/incident"

    params = {
        "sysparm_query": "opened_at>=" + since + "^ORDERBYDESCopened_at",
        "sysparm_limit": str(limit),
        "sysparm_fields": (
            "number,short_description,description,state,priority,"
            "assigned_to,category,close_notes,opened_at,sys_id"
        ),
        "sysparm_display_value": "true",
    }

    resp = requests.get(
        url,
        auth=(SN_USERNAME, SN_PASSWORD),
        params=params,
        headers={"Accept": "application/json"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json().get("result", [])


def extract_text_from_file(path):
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            reader = PdfReader(str(path))
            text_parts = []
            for page in reader.pages:
                text_parts.append(page.extract_text() or "")
            return "\n".join(text_parts)
        elif suffix == ".docx":
            d = docx.Document(str(path))
            return "\n".join(p.text for p in d.paragraphs)
        elif suffix in (".txt", ".md"):
            return path.read_text(encoding="utf-8", errors="ignore")
        else:
            return ""
    except Exception as e:
        print("Failed to extract " + str(path) + ": " + str(e))
        return ""


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    text = text.strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start += chunk_size - overlap
    return chunks


def ingest_documents_from_folder(folder):
    folder_path = Path(folder)
    if not folder_path.exists():
        raise RuntimeError("Folder not found: " + folder)

    supported = {".pdf", ".docx", ".txt", ".md"}
    files = [f for f in folder_path.rglob("*") if f.suffix.lower() in supported]

    if not files:
        return {"ingested_files": 0, "chunks": 0, "message": "No supported documents found."}

    all_chunks = []
    all_meta = []

    for f in files:
        raw_text = extract_text_from_file(f)
        chunks = chunk_text(raw_text)
        for i, chunk in enumerate(chunks):
            all_chunks.append(chunk)
            all_meta.append({
                "_type": "document",
                "source_file": f.name,
                "chunk_index": i,
                "content": chunk,
            })

    if not all_chunks:
        return {"ingested_files": len(files), "chunks": 0, "message": "Files found but no extractable text."}

    vectors = embed_texts(all_chunks)
    store.replace_by_type("document", vectors, all_meta)

    return {
        "ingested_files": len(files),
        "chunks": len(all_chunks),
        "message": "AEM documents indexed successfully.",
    }


def generate_answer(query, context_items):
    incident_ctx = []
    doc_ctx = []

    for item in context_items:
        if item.get("_type") == "document":
            header = "[Doc: " + str(item.get("source_file")) + " | chunk " + str(item.get("chunk_index")) + "]"
            doc_ctx.append(header + "\n" + str(item.get("content", "")))
        else:
            header = "[" + str(item.get("number")) + "] " + str(item.get("short_description"))
            body = (
                "Description: " + str(item.get("description", "")) + "\n"
                "State: " + str(item.get("state")) + " | Priority: " + str(item.get("priority")) +
                " | Assigned: " + str(item.get("assigned_to")) + "\n"
                "Resolution: " + str(item.get("close_notes", "N/A"))
            )
            incident_ctx.append(header + "\n" + body)

    context_block = ""
    if incident_ctx:
        context_block += "INCIDENT CONTEXT:\n" + "\n\n".join(incident_ctx) + "\n\n"
    if doc_ctx:
        context_block += "AEM DOCUMENTATION CONTEXT:\n" + "\n\n".join(doc_ctx)

    instructions = (
        "You are AIVISH, an AI assistant specialized in ServiceNow incident resolution and AEM "
        "(Adobe Experience Manager) best practices. Use ONLY the context below, which may include "
        "past incidents and AEM documentation or guidelines, to answer the user's question. If the "
        "context does not contain the answer, say so honestly. When relevant, cross-reference AEM "
        "guidelines to explain why an incident happened or how to properly resolve it. Reference "
        "incident numbers and document names when used."
    )

    prompt = (
        instructions + "\n\n"
        "CONTEXT:\n" + context_block + "\n\n"
        "QUESTION: " + query + "\n\n"
        "ANSWER:"
    )

    try:
        resp = requests.post(
            OLLAMA_URL,
            json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False},
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        return (
            "Could not reach Ollama at " + OLLAMA_URL +
            ". Start it with `ollama serve` and ensure the model '" + OLLAMA_MODEL +
            "' is pulled (`ollama pull " + OLLAMA_MODEL + "`)."
        )
    except Exception as e:
        return "LLM generation failed: " + str(e)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "total_indexed": store.count(),
        "incidents_indexed": store.count_by_type("incident"),
        "documents_indexed": store.count_by_type("document"),
    }


@app.post("/sync")
def sync_incidents(req: SyncRequest):
    incidents = fetch_servicenow_incidents(limit=req.limit, days_back=req.days_back)
    if not incidents:
        return {"synced": 0, "message": "No incidents returned from ServiceNow."}

    texts = [incident_to_text(inc) for inc in incidents]
    vectors = embed_texts(texts)

    meta_list = []
    for inc in incidents:
        m = dict(inc)
        m["_type"] = "incident"
        meta_list.append(m)

    store.replace_by_type("incident", vectors, meta_list)
    return {"synced": len(incidents), "message": "Incident index rebuilt successfully."}


@app.post("/ingest_docs")
def ingest_docs(req: IngestDocsRequest):
    result = ingest_documents_from_folder(req.folder)
    return result


@app.post("/query")
def query_rag(req: QueryRequest):
    if store.count() == 0:
        return {
            "answer": (
                "No incidents or documents indexed yet. Run /sync for ServiceNow incidents "
                "and/or /ingest_docs for AEM documentation first."
            ),
            "incidents": [],
        }

    query_vector = embed_texts([req.query])
    matches = store.search(query_vector, top_k=req.top_k)

    answer = generate_answer(req.query, matches)

    incidents_payload = []
    documents_payload = []

    for m in matches:
        if m.get("_type") == "document":
            preview = m.get("content", "")
            if len(preview) > 200:
                preview = preview[:200] + "..."
            documents_payload.append({
                "source_file": m.get("source_file"),
                "chunk_index": m.get("chunk_index"),
                "preview": preview,
            })
        else:
            incidents_payload.append({
                "number": m.get("number"),
                "short_description": m.get("short_description"),
                "description": m.get("description"),
                "state": m.get("state"),
                "priority": m.get("priority"),
                "assigned_to": m.get("assigned_to"),
                "opened_at": m.get("opened_at"),
            })

    return {"answer": answer, "incidents": incidents_payload, "documents": documents_payload}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
