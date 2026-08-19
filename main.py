"""
AIVISH backend: a local RAG pipeline for AEM and ServiceNow support.

The application has four main responsibilities:
1. Download recent ServiceNow incidents and index their text.
2. Read AEM source documents and split them into searchable chunks.
3. Store embeddings and metadata in a local FAISS index.
4. Retrieve relevant context and ask Ollama to generate a grounded answer.

The backend also derives metadata from the AEM folder hierarchy and uses
query-time metadata preferences with a broad-search fallback. The API response
shape remains compatible with the existing green UI.
"""

import os
import pickle
import re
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

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "aivish_data"
DATA_DIR.mkdir(exist_ok=True)
DOCS_DIR = BASE_DIR / "aem_docs"
DOCS_DIR.mkdir(exist_ok=True)
INDEX_PATH = DATA_DIR / "faiss.index"
META_PATH = DATA_DIR / "meta.pkl"
SKILL_PATH = BASE_DIR / "skill.md"


def load_skill():
    try:
        return SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


SKILL = load_skill()

EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
embedder = SentenceTransformer(EMBED_MODEL_NAME)
EMBED_DIM = embedder.get_sentence_embedding_dimension()
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
KNOWN_DOMAINS = {
    "foundation", "sites", "assets", "forms", "analytics", "development",
    "delivery", "operations", "incidents", "releases", "reference"
}
DOMAIN_ALIASES = {
    "site": "sites",
    "content fragment": "sites",
    "content fragments": "sites",
    "asset": "assets",
    "dam": "assets",
    "form": "forms",
    "dispatch": "delivery",
    "dispatcher": "delivery",
    "publish": "delivery",
    "publishing": "delivery",
    "incident": "incidents",
    "incidents": "incidents",
    "release": "releases",
}
TOPIC_ALIASES = {
    "dispatcher": ["dispatcher", "caching", "cache"],
    "publishing": ["publishing", "publish", "activation", "replication"],
    "replication": ["replication", "activation", "publish"],
    "components": ["component", "components", "core components"],
    "templates": ["template", "templates", "editable template"],
    "content-fragments": ["content fragment", "content fragments"],
    "forms": ["form", "forms", "adaptive form", "submission"],
    "metadata": ["metadata", "metadata schema", "metadata profile"],
    "troubleshooting": ["troubleshoot", "troubleshooting", "error", "issue", "problem"],
    "release-notes": ["release", "release notes", "deployment", "change"],
}

app = FastAPI(title="AIVISH RAG Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500"],
    allow_credentials=False,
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
    folder: str = "aem_docs"


class VectorStore:
    """FAISS store with metadata-aligned vector filtering for the current POC."""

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

    def replace_by_type(self, source_type, vectors, meta_list):
        # Reconstruct unaffected vectors so only the requested source type is
        # replaced. This keeps ServiceNow vectors when AEM docs are re-ingested.
        keep_vectors = []
        keep_meta = []
        if self.index.ntotal > 0:
            all_vectors = self.index.reconstruct_n(0, self.index.ntotal)
            for i, meta in enumerate(self.metadata):
                if meta.get("_type") != source_type:
                    keep_vectors.append(all_vectors[i])
                    keep_meta.append(meta)

        self.index = faiss.IndexFlatIP(EMBED_DIM)
        if keep_vectors:
            self.index.add(np.asarray(keep_vectors, dtype="float32"))
        if len(vectors) > 0:
            self.index.add(vectors)
        self.metadata = keep_meta + meta_list
        self.save()

    @staticmethod
    def _value_matches(actual, expected):
        if expected is None:
            return True
        if isinstance(expected, (list, tuple, set)):
            return str(actual).lower() in {str(value).lower() for value in expected}
        return str(actual).lower() == str(expected).lower()

    def matches_filters(self, metadata, filters):
        if not filters:
            return True
        for field, expected in filters.items():
            if expected in (None, [], ""):
                continue
            if not self._value_matches(metadata.get(field, ""), expected):
                return False
        return True

    def search(self, query_vector, top_k=6, filters=None, preferred=None):
        """Search filtered candidates, optionally boosting preferred metadata."""
        if self.index.ntotal == 0:
            return []

        all_vectors = self.index.reconstruct_n(0, self.index.ntotal)
        candidate_ids = [
            index for index, metadata in enumerate(self.metadata)
            if self.matches_filters(metadata, filters)
        ]
        if not candidate_ids:
            return []

        candidate_vectors = all_vectors[candidate_ids]
        scores = candidate_vectors @ query_vector[0]
        ranked = []
        for position, score in enumerate(scores):
            metadata = self.metadata[candidate_ids[position]]
            adjusted_score = float(score)
            if preferred:
                for field, values in preferred.items():
                    if self._value_matches(metadata.get(field, ""), values):
                        adjusted_score += 0.03
            ranked.append((adjusted_score, position))

        ranked.sort(reverse=True)
        results = []
        for score, position in ranked[:top_k]:
            item = dict(self.metadata[candidate_ids[position]])
            item["_score"] = float(score)
            results.append(item)
        return results

    def count(self):
        return self.index.ntotal if self.index else 0

    def count_by_type(self, source_type):
        return sum(1 for meta in self.metadata if meta.get("_type") == source_type)


store = VectorStore()


def normalize(vectors):
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1e-9
    return vectors / norms


def embed_texts(texts):
    vectors = embedder.encode(texts, convert_to_numpy=True, show_progress_bar=False)
    return normalize(vectors.astype("float32"))


def incident_to_text(incident):
    return (
        "Incident " + str(incident.get("number")) + ": " + str(incident.get("short_description", "")) + ". "
        "Description: " + str(incident.get("description", "")) + ". "
        "State: " + str(incident.get("state", "")) + ". Priority: " + str(incident.get("priority", "")) + ". "
        "Assigned to: " + str(incident.get("assigned_to", "")) + ". "
        "Category: " + str(incident.get("category", "")) + ". "
        "Resolution notes: " + str(incident.get("close_notes", "")) + "."
    )


def fetch_servicenow_incidents(limit=200, days_back=90):
    if not (SN_INSTANCE and SN_USERNAME and SN_PASSWORD):
        raise RuntimeError("ServiceNow credentials missing. Set SN_INSTANCE, SN_USERNAME, SN_PASSWORD in .env")

    since = (datetime.utcnow() - timedelta(days=days_back)).strftime("%Y-%m-%d %H:%M:%S")
    url = "https://" + SN_INSTANCE + "/api/now/table/incident"
    params = {
        "sysparm_query": "opened_at>=" + since + "^ORDERBYDESCopened_at",
        "sysparm_limit": str(limit),
        "sysparm_fields": "number,short_description,description,state,priority,assigned_to,category,close_notes,opened_at,sys_id",
        "sysparm_display_value": "true",
    }
    response = requests.get(url, auth=(SN_USERNAME, SN_PASSWORD), params=params, headers={"Accept": "application/json"}, timeout=30)
    response.raise_for_status()
    return response.json().get("result", [])


def extract_text_from_file(path):
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            reader = PdfReader(str(path))
            return "\n".join(page.extract_text() or "" for page in reader.pages)
        if suffix == ".docx":
            document = docx.Document(str(path))
            return "\n".join(paragraph.text for paragraph in document.paragraphs)
        if suffix in (".txt", ".md"):
            return path.read_text(encoding="utf-8", errors="ignore")
    except Exception as error:
        print(f"Failed to extract {path}: {error}")
    return ""


def derive_document_metadata(path, folder_path):
    relative_path = path.relative_to(folder_path)
    parts = list(relative_path.parts)
    domain = parts[0].lower() if len(parts) > 1 else "uncategorized"
    topic = parts[1].lower() if len(parts) > 2 else "uncategorized"
    subtopic = parts[2].lower() if len(parts) > 3 else "uncategorized"
    return {
        "relative_path": str(relative_path),
        "domain": domain,
        "topic": topic,
        "subtopic": subtopic,
        "file_format": path.suffix.lower().lstrip("."),
        "document_type": "documentation",
        "aem_version": "unknown",
        "environment": "general",
        "source_authority": "unknown",
        "approval_status": "unclassified",
    }


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    text = text.strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + chunk_size])
        start += chunk_size - overlap
    return chunks


def ingest_documents_from_folder(folder):
    folder_path = Path(folder)
    if not folder_path.is_absolute():
        folder_path = BASE_DIR / folder_path
    if not folder_path.exists():
        raise RuntimeError("Folder not found: " + str(folder_path))

    files = [path for path in folder_path.rglob("*") if path.suffix.lower() in SUPPORTED_EXTENSIONS]
    if not files:
        return {"ingested_files": 0, "chunks": 0, "message": "No supported documents found."}

    all_chunks = []
    all_meta = []
    for path in files:
        chunks = chunk_text(extract_text_from_file(path))
        base_metadata = derive_document_metadata(path, folder_path)
        for index, chunk in enumerate(chunks):
            all_chunks.append(chunk)
            all_meta.append({
                "_type": "document",
                "source_file": path.name,
                "chunk_index": index,
                "content": chunk,
                **base_metadata,
            })

    if not all_chunks:
        return {"ingested_files": len(files), "chunks": 0, "message": "Files found but no extractable text."}

    store.replace_by_type("document", embed_texts(all_chunks), all_meta)
    return {"ingested_files": len(files), "chunks": len(all_chunks), "message": "AEM documents indexed successfully."}


def infer_query_filters(query):
    query_lower = query.lower()
    filters = {}
    preferred = {}

    incident_match = re.search(r"\bINC\d{5,}\b", query, re.IGNORECASE)
    if incident_match:
        filters["number"] = incident_match.group(0).upper()

    version_match = re.search(r"\b(?:aem\s*)?(6\.5(?:\.\d+)?|cloud|as a cloud service)\b", query_lower)
    if version_match:
        filters["aem_version"] = version_match.group(1)

    detected_domains = []
    for domain in KNOWN_DOMAINS:
        if domain in query_lower:
            detected_domains.append(domain)
    for alias, domain in DOMAIN_ALIASES.items():
        if alias in query_lower and domain not in detected_domains:
            detected_domains.append(domain)
    if detected_domains:
        preferred["domain"] = detected_domains

    detected_topics = []
    for topic, aliases in TOPIC_ALIASES.items():
        if any(alias in query_lower for alias in aliases):
            detected_topics.append(topic)
    if detected_topics:
        preferred["topic"] = detected_topics

    environments = [value for value in ("author", "publish", "dispatcher", "cdn") if value in query_lower]
    if environments:
        preferred["environment"] = environments

    error_codes = re.findall(r"\b(?:HTTP\s*)?(?:4\d{2}|5\d{2})\b", query_lower)
    if error_codes:
        preferred["error_code"] = error_codes

    return filters, preferred


def search_for_query(query, top_k):
    filters, preferred = infer_query_filters(query)
    query_vector = embed_texts([query])

    # Exact incident IDs are hard constraints. Inferred domain/topic values
    # are preferences so ambiguous questions do not lose relevant evidence.
    exact_matches = store.search(query_vector, top_k=top_k, filters=filters)
    if filters and exact_matches:
        return exact_matches, filters, preferred, False

    preferred_matches = store.search(query_vector, top_k=top_k, preferred=preferred)
    if preferred_matches:
        return preferred_matches, filters, preferred, True

    broad_matches = store.search(query_vector, top_k=top_k)
    return broad_matches, filters, preferred, True


def format_source_context(item):
    if item.get("_type") == "document":
        return (
            f"[Document: {item.get('source_file')}]\n"
            f"Path: {item.get('relative_path', item.get('source_file'))}\n"
            f"Domain: {item.get('domain', 'unknown')} | Topic: {item.get('topic', 'unknown')} | "
            f"Subtopic: {item.get('subtopic', 'unknown')}\n"
            f"Format: {item.get('file_format', 'unknown')} | Version: {item.get('aem_version', 'unknown')} | "
            f"Environment: {item.get('environment', 'general')}\n"
            f"Content:\n{item.get('content', '')}"
        )
    return (
        f"[ServiceNow incident: {item.get('number')}]\n"
        f"Short description: {item.get('short_description', '')}\n"
        f"Description: {item.get('description', '')}\n"
        f"State: {item.get('state')} | Priority: {item.get('priority')} | Assigned: {item.get('assigned_to')}\n"
        f"Resolution: {item.get('close_notes', 'N/A')}"
    )


def generate_answer(query, context_items, filters=None, preferred=None, fallback_used=False):
    context = "\n\n".join(format_source_context(item) for item in context_items)
    retrieval_note = (
        f"Inferred retrieval preferences: {preferred}. Applied exact filters: {filters}. "
        f"Broad fallback used: {fallback_used}.\n\n"
    )
    prompt = (
        "You are AIVISH, an AI assistant specialized in ServiceNow incident resolution and AEM best practices. "
        "Follow these AIVISH operating instructions:\n" + SKILL + "\n\n"
        "Use only the retrieved evidence below and the user's question. Do not invent facts. "
        "Separate confirmed facts from hypotheses. If evidence is insufficient, say so honestly. "
        "Reference incident numbers and document paths when used.\n\n"
        + retrieval_note + "RETRIEVED EVIDENCE:\n" + context
        + "\n\nQUESTION: " + query + "\n\nANSWER:"
    )

    try:
        response = requests.post(OLLAMA_URL, json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False}, timeout=120)
        response.raise_for_status()
        return response.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        return f"Could not reach Ollama at {OLLAMA_URL}. Start it with `ollama serve` and pull `{OLLAMA_MODEL}`."
    except Exception as error:
        return "LLM generation failed: " + str(error)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "total_indexed": store.count(),
        "incidents_indexed": store.count_by_type("incident"),
        "documents_indexed": store.count_by_type("document"),
        "model": OLLAMA_MODEL,
    }


@app.post("/sync")
def sync_incidents(request: SyncRequest):
    incidents = fetch_servicenow_incidents(limit=request.limit, days_back=request.days_back)
    if not incidents:
        return {"synced": 0, "message": "No incidents returned from ServiceNow."}
    metadata = []
    for incident in incidents:
        item = dict(incident)
        item["_type"] = "incident"
        metadata.append(item)
    store.replace_by_type("incident", embed_texts([incident_to_text(item) for item in incidents]), metadata)
    return {"synced": len(incidents), "message": "Incident index rebuilt successfully."}


@app.post("/ingest_docs")
def ingest_docs(request: IngestDocsRequest):
    return ingest_documents_from_folder(request.folder)


@app.post("/query")
def query_rag(request: QueryRequest):
    if store.count() == 0:
        return {
            "answer": "No incidents or documents indexed yet. Run Sync ServiceNow and/or Ingest AEM Documents first.",
            "incidents": [],
            "documents": [],
        }

    matches, filters, preferred, fallback_used = search_for_query(request.query, request.top_k)
    answer = generate_answer(request.query, matches, filters, preferred, fallback_used)
    incidents = []
    documents = []
    for item in matches:
        if item.get("_type") == "document":
            preview = item.get("content", "")
            documents.append({
                "source_file": item.get("source_file"),
                "chunk_index": item.get("chunk_index"),
                "preview": preview[:200] + ("..." if len(preview) > 200 else ""),
            })
        else:
            incidents.append({
                "number": item.get("number"),
                "short_description": item.get("short_description"),
                "description": item.get("description"),
                "state": item.get("state"),
                "priority": item.get("priority"),
                "assigned_to": item.get("assigned_to"),
                "opened_at": item.get("opened_at"),
            })
    return {"answer": answer, "incidents": incidents, "documents": documents}


if __name__ == "__main__":
    # Running this file directly starts the same development server as the
    # documented command, which is convenient when testing locally.
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)