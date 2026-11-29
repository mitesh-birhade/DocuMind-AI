# DocuMind AI

DocuMind AI is a local-first document assistant built with FastAPI, Streamlit, SQLite, ChromaDB, Sentence Transformers, and Ollama. Upload PDF, DOCX, and UTF-8 TXT documents; chat with citations, summarize, compare, search semantically, and generate quizzes.

## Requirements

- Python 3.12
- Ollama installed and running locally
- The configured Ollama model pulled locally (default: `qwen2.5:3b`)

## Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
ollama pull qwen2.5:3b
```

Set `DOCUMIND_SECRET_KEY` in `.env` to a unique, long random value before using real accounts. The application loads this file automatically. The default development key is not suitable for a shared or public deployment. The embedding model downloads on first use and is cached by Sentence Transformers.

Start the API and UI in separate terminals from the project directory:

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn backend.documind.main:app --reload
```

```powershell
.\.venv\Scripts\Activate.ps1
streamlit run streamlit_app.py
```

Open the Streamlit URL (usually `http://localhost:8501`). The API docs are at `http://localhost:8000/docs`. To use a non-default API URL, set `DOCUMIND_API_URL`.

## Features

- Email/password registration and login with salted PBKDF2-HMAC password hashes and signed, expiring bearer tokens.
- Per-user document and chat isolation; PDF page citations are preserved in vector metadata.
- Upload validation and extraction for PDF, DOCX, and UTF-8 TXT.
- Multilingual semantic retrieval and grounded Ollama responses, with an explicit no-relevant-context answer.
- Semantic passage search from the document library, with source document and page references.
- Short/detailed summaries, document comparisons, four-option quizzes, and downloadable TXT/PDF outputs.
- SQLite persistence for accounts, document metadata/text, and chat history; ChromaDB persistence for embeddings.

DOCX and TXT formats do not encode reliable printed page boundaries in this text-extraction flow, so their citations refer to page 1. PDF citations use the actual PDF page number. Scanned PDFs require OCR and currently return an extraction error when no text layer is present.

## Data and configuration

All local app data is stored in `data/` by default (SQLite, uploaded originals, and ChromaDB). Set `DOCUMIND_DATA_DIR` to move it. Ollama URL/model, embedding model, and upload limit are configurable via environment variables documented in `.env.example`.

The service is intended for local development. Before public deployment, configure a strong secret, add HTTPS and deployment-grade rate limiting, review CORS, and use a production-grade identity/session strategy. Streamlit authentication tokens are held in the user's Streamlit session.
