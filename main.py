"""
AIVISH backend: a local RAG pipeline for AEM and ServiceNow support.

The application has four main responsibilities:
1. Download recent ServiceNow incidents and index their text.
2. Read AEM source documents and split them into searchable chunks.
3. Store embeddings and metadata in a local FAISS index.
4. Retrieve relevant context and ask Ollama to generate a grounded answer.

The API is intentionally read-heavy. The sync and ingestion endpoints rebuild
one source type at a time, while the query endpoint searches both source types.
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

# Load configuration from .env without putting credentials into source control.
load_dotenv()

SN_INSTANCE = os.getenv("SN_INSTANCE", "")
SN_USERNAME = os.getenv("SN_USERNAME", "")
SN_PASSWORD = os.getenv("SN_PASSWORD", "")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")

# Resolve paths relative to this file so the project works no matter where it
# was cloned. The generated index is local machine data, not source code.
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "aivish_data"
DATA_DIR.mkdir(exist_ok=True)
DOCS_DIR = BASE_DIR / "aem_docs"
DOCS_DIR.mkdir(exist_ok=True)
INDEX_PATH = DATA_DIR / "faiss.index"
META_PATH = DATA_DIR / "meta.pkl"
SKILL_PATH = BASE_DIR / "skill.md"


def load_skill():
    # Load the human-readable operating instructions without failing backend
    # startup if the optional skill file is temporarily unavailable.
    try:
        return SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


# Load the skill once at startup. It is included in each Ollama prompt while
# the API response structure and existing UI remain unchanged.
SKILL = load_skill()

# This compact embedding model is used for both documents and user questions.
# Both must use the same model so their vectors can be compared meaningfully.
EMBED_MODEL_NAME = "all-MiniLM-L6-v2"
embedder = SentenceTransformer(EMBED_MODEL_NAME)
EMBED_DIM = embedder.get_sentence_embedding_dimension()

# Overlapping chunks preserve context when an important sentence crosses a
# chunk boundary. These values balance retrieval quality and index size.
CHUNK_SIZE = 800
CHUNK_OVERLAP = 150

app = FastAPI(title="AIVISH RAG Backend")

# The original UI is served from port 5500 and calls this API on port 8000.
# Both localhost spellings are allowed because browsers treat hostnames as
# different origins even when they refer to the same computer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5500", "http://localhost:5500"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    """Payload accepted by the natural-language query endpoint."""

    query: str
    top_k: int = 6


class SyncRequest(BaseModel):
    """Controls how many recent ServiceNow incidents are downloaded."""

    limit: int = 200
    days_back: int = 90


class IngestDocsRequest(BaseModel):
    """Identifies the local folder containing AEM source documents."""

    folder: str = "aem_docs"


class VectorStore:
    """Small FAISS wrapper that keeps vectors and source metadata together."""

    def __init__(self):
        self.index = None
        self.metadata = []
        self._load()

    def _load(self):
        # Reuse an existing local index after a restart. If none exists, start
        # with an empty cosine-similarity index.
        if INDEX_PATH.exists() and META_PATH.exists():
            self.index = faiss.read_index(str(INDEX_PATH))
            with open(META_PATH, "rb") as f:
                self.metadata = pickle.load(f)
        else:
            self.index = faiss.IndexFlatIP(EMBED_DIM)
            self.metadata = []

    def save(self):
        # FAISS stores vectors separately from our metadata, so save both
        # files together whenever the index changes.
        faiss.write_index(self.index, str(INDEX_PATH))
        with open(META_PATH, "wb") as f:
            pickle.dump(self.metadata, f)

    def replace_by_type(self, source_type, vectors, meta_list):
        # A sync replaces only its own source type. For example, refreshing
        # ServiceNow incidents leaves the AEM document vectors untouched.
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

    def search(self, query_vector, top_k=6):
        # Return the highest-scoring metadata records for one embedded query.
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
        return sum(1 for meta in self.metadata if meta.get("_type") == source_type)


# Loading the store once lets all API requests share the current local index.
store = VectorStore()


def normalize(vectors):
    # Unit-length vectors make inner-product search behave like cosine
    # similarity, which is useful for comparing text meaning.
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1e-9
    return vectors / norms


def embed_texts(texts):
    # Use the same embedding model for source text and incoming questions.
    vectors = embedder.encode(texts, convert_to_numpy=True, show_progress_bar=False)
    return normalize(vectors.astype("float32"))


def incident_to_text(incident):
    # Combine the fields that are most useful when finding similar incidents.
    return (
        "Incident " + str(incident.get("number")) + ": " + str(incident.get("short_description", "")) + ". "
        "Description: " + str(incident.get("description", "")) + ". "
        "State: " + str(incident.get("state", "")) + ". Priority: " + str(incident.get("priority", "")) + ". "
        "Assigned to: " + str(incident.get("assigned_to", "")) + ". "
        "Category: " + str(incident.get("category", "")) + ". "
        "Resolution notes: " + str(incident.get("close_notes", "")) + "."
    )


def fetch_servicenow_incidents(limit=200, days_back=90):
    # Pull recent incidents through the ServiceNow Table API. Credentials are
    # read only from .env and never returned to the browser.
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
    # Convert supported document formats into plain text before chunking.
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


def chunk_text(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    # Split long text into overlapping pieces so each retrieved result carries
    # enough surrounding context for the LLM to answer correctly.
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
    # Resolve relative paths from the project directory, not the caller's
    # current terminal directory. This makes the UI and startup script agree.
    folder_path = Path(folder)
    if not folder_path.is_absolute():
        folder_path = BASE_DIR / folder_path
    if not folder_path.exists():
        raise RuntimeError("Folder not found: " + str(folder_path))

    supported = {".pdf", ".docx", ".txt", ".md"}
    files = [path for path in folder_path.rglob("*") if path.suffix.lower() in supported]
    if not files:
        return {"ingested_files": 0, "chunks": 0, "message": "No supported documents found."}

    all_chunks = []
    all_meta = []
    for path in files:
        chunks = chunk_text(extract_text_from_file(path))
        for index, chunk in enumerate(chunks):
            all_chunks.append(chunk)
            all_meta.append({"_type": "document", "source_file": path.name, "chunk_index": index, "content": chunk})

    if not all_chunks:
        return {"ingested_files": len(files), "chunks": 0, "message": "Files found but no extractable text."}

    # Replace old document chunks so removing or editing a source file does not
    # leave stale text in the searchable index.
    store.replace_by_type("document", embed_texts(all_chunks), all_meta)
    return {"ingested_files": len(files), "chunks": len(all_chunks), "message": "AEM documents indexed successfully."}


def generate_answer(query, context_items):
    # Format retrieved incidents and document chunks into a clearly labelled
    # prompt. Labels help the model distinguish internal evidence sources.
    incident_context = []
    document_context = []
    for item in context_items:
        if item.get("_type") == "document":
            document_context.append(f"[Doc: {item.get('source_file')} | chunk {item.get('chunk_index')}]\n{item.get('content', '')}")
        else:
            incident_context.append(
                f"[{item.get('number')}] {item.get('short_description')}\n"
                f"Description: {item.get('description', '')}\n"
                f"State: {item.get('state')} | Priority: {item.get('priority')} | Assigned: {item.get('assigned_to')}\n"
                f"Resolution: {item.get('close_notes', 'N/A')}"
            )

    context = ""
    if incident_context:
        context += "INCIDENT CONTEXT:\n" + "\n\n".join(incident_context) + "\n\n"
    if document_context:
        context += "AEM DOCUMENTATION CONTEXT:\n" + "\n\n".join(document_context)

    prompt = (
        "You are AIVISH, an AI assistant specialized in ServiceNow incident resolution and AEM best practices. "
        "Follow these AIVISH operating instructions:\n" + SKILL + "\n\n"
        "Use only the context below. If it does not contain the answer, say so honestly. Reference incident "
        "numbers and document names when used.\n\nCONTEXT:\n" + context + "\n\nQUESTION: " + query + "\n\nANSWER:"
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
    # The UI polls this endpoint to show whether the backend is online and how
    # many incidents and document chunks are currently indexed.
    return {"status": "ok", "total_indexed": store.count(), "incidents_indexed": store.count_by_type("incident"), "documents_indexed": store.count_by_type("document"), "model": OLLAMA_MODEL}


@app.post("/sync")
def sync_incidents(request: SyncRequest):
    # Rebuild only the incident portion of the index while preserving AEM data.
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
    # Ingesting is deliberately explicit so a colleague controls when local
    # documents are added or refreshed in the index.
    return ingest_documents_from_folder(request.folder)


@app.post("/query")
def query_rag(request: QueryRequest):
    # Search both indexed source types, generate an answer from the matches,
    # and return the evidence separately so the UI can render source cards.
    if store.count() == 0:
        return {"answer": "No incidents or documents indexed yet. Run Sync ServiceNow and/or Ingest AEM Documents first.", "incidents": [], "documents": []}

    matches = store.search(embed_texts([request.query]), top_k=request.top_k)
    answer = generate_answer(request.query, matches)
    incidents = []
    documents = []
    for item in matches:
        if item.get("_type") == "document":
            preview = item.get("content", "")
            documents.append({"source_file": item.get("source_file"), "chunk_index": item.get("chunk_index"), "preview": preview[:200] + ("..." if len(preview) > 200 else "")})
        else:
            incidents.append({"number": item.get("number"), "short_description": item.get("short_description"), "description": item.get("description"), "state": item.get("state"), "priority": item.get("priority"), "assigned_to": item.get("assigned_to"), "opened_at": item.get("opened_at")})
    return {"answer": answer, "incidents": incidents, "documents": documents}


if __name__ == "__main__":
    # Running this file directly starts the same development server as the
    # documented command, which is convenient when testing locally.
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)