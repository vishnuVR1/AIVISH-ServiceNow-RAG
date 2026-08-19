# AIVISH — ServiceNow + AEM Incident RAG

AIVISH is a local retrieval-augmented generation (RAG) assistant for investigating AEM-related issues. It combines ServiceNow incident history with AEM documentation, retrieves relevant context, and asks a local Ollama model to produce a grounded answer.

## How it works

```text
AEM documents ─┐
               ├─ extract text → split into chunks → create embeddings → FAISS index
ServiceNow ────┘

User question → retrieve similar incidents/documents → build context → Ollama answer
```

The green web UI runs on port `5500`. The FastAPI backend runs on port `8000`.

## Requirements

- Python 3.10–3.13 is recommended for the current dependency set.
- Git.
- Ollama with the configured model.
- Access to the ServiceNow instance if incident sync is required.
- AEM documents in the `aem_docs` folder.

## First-time setup

```bash
git clone https://github.com/vishnuVR1/AIVISH-ServiceNow-RAG.git
cd AIVISH-ServiceNow-RAG
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The virtual environment is created locally and should not be committed. It keeps AIVISH dependencies separate from other Python projects.

## Environment configuration

Create a local `.env` file in the project directory:

```dotenv
SN_INSTANCE=your-instance.service-now.com
SN_USERNAME=your-servicenow-username
SN_PASSWORD=your-servicenow-password
OLLAMA_MODEL=llama3.1
OLLAMA_URL=http://127.0.0.1:11434/api/generate
```

Never commit `.env`, passwords, tokens, or other credentials. The repository `.gitignore` excludes local secrets and generated data.

## Start AIVISH

The portable startup script detects the folder where it lives and uses `.venv`:

```bash
chmod +x start_aivish.command
./start_aivish.command
```

Or start each service manually.

Terminal 1 — Ollama:

```bash
ollama serve
```

Terminal 2 — backend:

```bash
source .venv/bin/activate
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Terminal 3 — original green UI:

```bash
python3 -m http.server 5500 --bind 127.0.0.1 --directory .
```

Open the UI at:

```text
http://127.0.0.1:5500/index.html
```

The backend health endpoint is:

```text
http://127.0.0.1:8000/health
```

Do not use the FastAPI root as the UI when running the original frontend. The frontend calls the API at `http://127.0.0.1:8000`.

## Data operations

### Ingest AEM documents

Place PDF, DOCX, TXT, or Markdown files in `aem_docs`, then use the UI's **Ingest AEM Documents** button. The equivalent API request is:

```bash
curl -X POST http://127.0.0.1:8000/ingest_docs \
  -H 'Content-Type: application/json' \
  -d '{"folder":"aem_docs"}'
```

### Sync ServiceNow incidents

Set the ServiceNow values in `.env`, then use **Sync ServiceNow** in the UI. The equivalent API request is:

```bash
curl -X POST http://127.0.0.1:8000/sync \
  -H 'Content-Type: application/json' \
  -d '{"limit":10,"days_back":90}'
```

### Run a query

```bash
curl -X POST http://127.0.0.1:8000/query \
  -H 'Content-Type: application/json' \
  -d '{"query":"How do I troubleshoot an AEM publishing issue?","top_k":8}'
```

### Check index health

```bash
curl http://127.0.0.1:8000/health
```

The response reports the number of indexed incident records and AEM document chunks.

## Important folders

```text
main.py              FastAPI backend and RAG pipeline
index.html           Original green AIVISH UI
style.css            Original UI styling
app.js               Browser behavior and API calls
start_aivish.command Portable local startup script
requirements.txt     Python dependencies
aem_docs/            Source AEM documents
aivish_data/         Generated FAISS index and metadata; not committed
```

## Troubleshooting

- `ModuleNotFoundError`: activate `.venv` and run `python -m pip install -r requirements.txt`.
- Backend offline in the UI: check `curl http://127.0.0.1:8000/health` and confirm the UI is opened from port `5500`.
- CSS or JavaScript returns 404: start `python3 -m http.server 5500 --directory .` from the project directory.
- No query results: ingest AEM documents and/or sync ServiceNow incidents first.
- Ollama connection error: start `ollama serve` and confirm the selected model is available.
- ServiceNow sync error: verify `.env`, network access, API permissions, and the instance hostname.

## Backups and safe changes

Keep the downloaded stable ZIP backup outside the working directory. Before changing code, copy or archive the current project. Make small changes and test `/health`, `/ingest_docs`, `/sync`, and `/query` individually before changing the UI or adding chat behavior.

Do not commit `.env`, `.venv`, `venv`, `aivish_data`, logs, or private source material unless your organization explicitly requires it.
