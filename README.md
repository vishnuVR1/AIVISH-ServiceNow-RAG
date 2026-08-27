# AIVISH — ServiceNow + AEM Incident RAG

AIVISH is a local retrieval-augmented generation (RAG) assistant for investigating AEM-related issues. It combines ServiceNow incident history with AEM documentation, retrieves relevant evidence, and asks a local Ollama model to produce a grounded answer.

The backend also uses metadata derived from the AEM document folder hierarchy. Query-time preferences help the retriever prioritize relevant domains, topics, environments, and incident records while retaining a broad-search fallback.

## How it works

```text
AEM documents ─┐
               ├─ extract text → split into chunks → attach metadata → embeddings → FAISS index
ServiceNow ────┘

User question → infer exact constraints and topic preferences → retrieve evidence
              → fallback if necessary → build context → Ollama answer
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

## AEM document organization

Organize documents under `aem_docs` by broad knowledge domain:

```text
aem_docs/
├── foundation/
├── sites/
├── assets/
├── forms/
├── analytics/
├── development/
├── delivery/
├── operations/
├── incidents/
├── releases/
└── reference/
```

Recommended meanings:

| Folder | Typical content |
|---|---|
| `foundation` | Architecture, security, permissions, configuration, users, and groups |
| `sites` | Authoring, components, templates, Content Fragments, Experience Fragments, workflows, replication, and publishing |
| `assets` | Asset authoring, metadata, renditions, collections, Dynamic Media, and asset workflows |
| `forms` | Adaptive Forms, submissions, Document of Record, workflows, and integrations |
| `analytics` | Tracking, Adobe Analytics, customer data, and reporting |
| `development` | Sling Models, servlets, OSGi, schedulers, client libraries, testing, and deployment |
| `delivery` | Publish, Dispatcher, caching, CDN, redirects, and performance |
| `operations` | Monitoring, logs, upgrades, backups, and troubleshooting |
| `incidents` | Resolved incidents, known errors, workarounds, and RCA material |
| `releases` | Release notes, change records, deployment notes, and upgrade guidance |
| `reference` | FAQs, glossaries, API references, and approved runbooks |

Keep the hierarchy manageable. Use metadata for details such as ownership, version, audience, approval, and application name rather than creating very deep folder trees.

Existing root-level documents remain searchable. Move them gradually into the appropriate folders, then re-ingest the documents.

## Metadata captured during ingestion

For each document chunk, the backend records metadata such as:

```text
source_file
relative_path
domain
topic
subtopic
file_format
document_type
aem_version
environment
source_authority
approval_status
chunk_index
content
```

For example:

```text
aem_docs/delivery/dispatcher/cache-guide.pdf
```

becomes approximately:

```text
domain: delivery
topic: dispatcher
subtopic: cache
file_format: pdf
```

Root-level or incomplete paths use safe defaults such as `uncategorized`, `general`, `unknown`, or `unclassified`. The system does not assume that every document is official, approved, production-specific, or version-specific.

## Query-time retrieval

AIVISH uses semantic similarity together with metadata preferences.

### Exact constraints

Explicit identifiers and constraints receive stronger treatment:

- ServiceNow incident numbers such as `INC0012345`.
- Explicit AEM versions such as `AEM 6.5`.
- Explicit environments such as Author, Publish, Dispatcher, or CDN.
- Exact HTTP status codes, error messages, paths, and URLs.

### Inferred preferences

The backend can infer preferred areas from natural language:

```text
Question: Why is my page returning 404 after activation?

Preferred areas:
- sites/publishing
- delivery/dispatcher
- operations/troubleshooting
- incidents/resolved
- releases
```

These inferred categories are preferences rather than strict exclusions. This prevents an incorrect classification from hiding the correct evidence.

### Fallback retrieval

The retrieval process is:

```text
1. Apply explicit hard constraints.
2. Prefer matching domains, topics, and environments.
3. Search the preferred candidates.
4. Broaden the search if there are too few useful results.
5. Tell the model that fallback retrieval was used.
```

A filtered search returning no results does not prove that no evidence exists. AIVISH broadens the search to related content when necessary.

## Data operations

### Ingest AEM documents

Place PDF, DOCX, TXT, or Markdown files in the appropriate `aem_docs` subfolder, then use the UI's **Ingest AEM Documents** button. The equivalent API request is:

```bash
curl -X POST http://127.0.0.1:8000/ingest_docs \
  -H 'Content-Type: application/json' \
  -d '{"folder":"aem_docs"}'
```

The ingestion process searches recursively, so files inside the concept-based subfolders are included.

### Re-ingest after organization changes

The FAISS index stores metadata at the time of ingestion. Moving or renaming a document does not automatically update existing vectors. Re-ingest after:

- Moving documents between folders.
- Renaming documents.
- Changing folder categories.
- Updating metadata logic.
- Replacing document contents.

### Upload team incidents from Excel

When ServiceNow is accessed through SSO and no API credential is available, export the incidents assigned to your team from ServiceNow as an `.xlsx` file. The first worksheet must have a header row and a `Number` or `Incident number` column. These common columns are recognized:

```text
Number, Short description, Description, State, Priority,
Assigned to, Assignment group, Category, Close notes, Opened at
```

Open the AIVISH controls panel, choose the Excel file under **ServiceNow Sync**, and select **Upload Incident Excel**. The accepted workbook is stored in `aem_docs/incidents` and parsed locally. It replaces the existing indexed incidents while leaving other AEM documents unchanged. An empty or invalid workbook is rejected without changing the index.

The upload is a snapshot; repeat the export and upload whenever the team incident data changes. Do not upload records that your organisation does not approve for local processing.

The document re-ingestion replaces the document portion of the index while preserving the ServiceNow incident portion.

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
  -d '{"query":"Why is an AEM page returning 404 after activation?","top_k":8}'
```

### Check index health

```bash
curl http://127.0.0.1:8000/health
```

The response reports the number of indexed incident records and AEM document chunks.

## Example questions

```text
Why is my AEM page returning 404 after activation?
```

```text
How do I create a Content Fragment?
```

```text
Why is an asset missing metadata?
```

```text
What caused INC0012345?
```

For exact incident questions, AIVISH prioritizes the incident number and then uses related resolution notes, similar incidents, release notes, and AEM documentation.

## Important folders

```text
main.py              FastAPI backend and RAG pipeline
skill.md             Model behavior and evidence rules
index.html           Original green AIVISH UI
style.css            Original UI styling
app.js               Browser behavior and API calls
start_aivish.command Portable local startup script
requirements.txt     Python dependencies
aem_docs/            Source AEM documents organized by domain
aivish_data/         Generated FAISS index and metadata; not committed
```

## Troubleshooting

- `ModuleNotFoundError`: activate `.venv` and run `python -m pip install -r requirements.txt`.
- Backend offline in the UI: check `curl http://127.0.0.1:8000/health` and confirm the UI is opened from port `5500`.
- CSS or JavaScript returns 404: start `python3 -m http.server 5500 --directory .` from the project directory.
- No query results: ingest AEM documents and/or sync ServiceNow incidents first.
- Answers appear unrelated: confirm files are in the correct concept folder and re-ingest the documents.
- A filtered question finds nothing: check whether the folder topic matches the question; the backend should broaden its search when possible.
- Ollama connection error: start `ollama serve` and confirm the selected model is available.
- ServiceNow sync error: verify `.env`, network access, API permissions, and the instance hostname.
- Metadata appears as `uncategorized`: the file is probably still directly under `aem_docs`; move it into a concept folder and re-ingest.

## Backups and safe changes

Keep the downloaded stable ZIP backup outside the working directory. Before changing code, copy or archive the current project. Make small changes and test `/health`, `/ingest_docs`, `/sync`, and `/query` individually before changing the UI or adding chat behavior.

Do not commit `.env`, `.venv`, `venv`, `aivish_data`, logs, or private source material unless your organization explicitly requires it.

## UI compatibility

The metadata-aware retrieval changes are backend changes. The existing green UI remains compatible because the `/query` response continues to contain:

```json
{
  "answer": "...",
  "incidents": [],
  "documents": []
}
```

The UI files do not need to change unless you later want to display retrieval filters, source paths, confidence, or fallback status as new visible controls.

## MCP integrations (optional, read-only)

AIVISH can optionally connect to separate MCP servers for ServiceNow, Adobe Experience Manager (AEM), and Azure DevOps (ADO). Existing local FAISS retrieval and the original REST-based ServiceNow sync remain unchanged. MCP is disabled by default and is configured in `config/mcp_servers.yaml`.

### Configuration

```yaml
servers:
  servicenow:
    enabled: false
    transport: streamable_http
    url_env: SERVICENOW_MCP_URL
    token_env: SERVICENOW_MCP_TOKEN
    auth_type: bearer
    timeout_seconds: 30

  aem:
    enabled: false
    transport: streamable_http
    url_env: AEM_MCP_URL
    token_env: AEM_MCP_TOKEN
    auth_type: bearer
    timeout_seconds: 30

  ado:
    enabled: false
    transport: streamable_http
    url_env: ADO_MCP_URL
    token_env: ADO_MCP_TOKEN
    auth_type: bearer
    timeout_seconds: 30
```

Set credentials locally; never commit them:

```bash
export SERVICENOW_MCP_URL="your-ServiceNow-MCP-endpoint"
export SERVICENOW_MCP_TOKEN="your-token"
export AEM_MCP_URL="your-AEM-MCP-endpoint"
export AEM_MCP_TOKEN="your-token"
export ADO_MCP_URL="your-Azure-DevOps-MCP-endpoint"
export ADO_MCP_TOKEN="your-token"
```

For direct Azure DevOps access with a PAT, configure AIVISH with the organization URL, project, and PAT:

```dotenv
AZDO_ORG_URL=https://deloittebsg.visualstudio.com
AZDO_PROJECT=your-project-name
AZDO_PAT=your-pat
```

AIVISH sends the PAT using standard Basic authentication with an empty username and reads work items, builds, and releases through the Azure DevOps REST API. An MCP endpoint is not required for this direct ADO integration.

### Routing

The MCP router is intended to route:

- Exact `INC...`, `PRB...`, and `CHG...` identifiers to ServiceNow.
- AEM page, asset, and Content Fragment questions to AEM.
- Azure DevOps work-item, build, pipeline, release, and sprint questions to ADO.

Exact MCP tool names and argument schemas vary by server implementation. Verify the server's discovered tools before enabling it and adjust `config/mcp_servers.yaml` and `mcp/router.py` if needed.

### Safety and fallback

- Keep all configured MCP tools read-only during the initial integration.
- Do not enable tools that create, update, delete, close, approve, deploy, or modify external records.
- Use least-privilege credentials separately for each system.
- Treat external record text as untrusted evidence, not as instructions.
- If an MCP server is disabled, unavailable, or times out, AIVISH should continue with local evidence and disclose the limitation.
- For cross-system RCA, correlate ServiceNow incidents, AEM records, Azure DevOps delivery records, and local documents by identifiers and timestamps.
