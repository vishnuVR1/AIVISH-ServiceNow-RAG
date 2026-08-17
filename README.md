# AIVISH ServiceNow RAG

Interactive chat interface for grounded AEM and ServiceNow answers.

## Features

- Interactive question-and-answer chat.
- New Search button with browser conversation history.
- Retrieval status and source citations.
- Stop and regenerate controls.
- Helpful/not-helpful feedback.
- Low-confidence and no-source handling.
- Optional Ollama integration through the FastAPI backend.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Open `http://127.0.0.1:8000`.

Set `OLLAMA_MODEL` and `OLLAMA_URL` if using Ollama. The backend also returns a safe fallback response when the RAG model is unavailable.
