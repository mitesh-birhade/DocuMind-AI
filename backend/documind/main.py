import json
import sqlite3
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field

from .config import ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, UPLOAD_DIR
from .database import connect, initialize_database
from .documents import extract_document, split_into_chunks
from .rag import (
    answer_question,
    compare_texts,
    create_quiz,
    delete_document_chunks,
    index_document,
    search_documents,
    summarize_text,
)
from .security import create_access_token, get_current_user, hash_password, verify_password


@asynccontextmanager
async def lifespan(_app):
    initialize_database()
    yield


app = FastAPI(title="DocuMind AI API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None


class SummaryRequest(BaseModel):
    document_id: str
    style: str = Field(pattern="^(short|detailed)$")


class CompareRequest(BaseModel):
    first_document_id: str
    second_document_id: str


class QuizRequest(BaseModel):
    document_id: str
    question_count: int = Field(default=5, ge=3, le=10)


def _owned_document(user_id, document_id):
    with connect() as db:
        document = db.execute(
            """SELECT id, name, file_path, file_type, page_count, extracted_text, created_at
               FROM documents WHERE id = ? AND user_id = ?""",
            (document_id, user_id),
        ).fetchone()
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return dict(document)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/register", status_code=201)
def register(payload: RegisterRequest):
    user_id = str(uuid.uuid4())
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO users (id, email, password_hash) VALUES (?, ?, ?)",
                (user_id, payload.email.lower(), hash_password(payload.password)),
            )
    except sqlite3.IntegrityError as error:
        if "UNIQUE constraint failed" in str(error):
            raise HTTPException(status_code=409, detail="An account with this email already exists")
        raise
    return {"id": user_id, "email": payload.email.lower()}


@app.post("/auth/login")
def login(payload: LoginRequest):
    with connect() as db:
        user = db.execute(
            "SELECT id, email, password_hash FROM users WHERE email = ?",
            (payload.email.lower(),),
        ).fetchone()
    if user is None or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return {
        "access_token": create_access_token(user["id"]),
        "token_type": "bearer",
        "user": {"id": user["id"], "email": user["email"]},
    }


@app.get("/auth/me")
def current_user(user=Depends(get_current_user)):
    return user


@app.post("/documents", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    user=Depends(get_current_user),
):
    filename = Path(file.filename or "").name
    extension = Path(filename).suffix.lower()
    if not filename or extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload a PDF, DOCX or TXT file")
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File is too large. Maximum size is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )
    try:
        pages, page_count = extract_document(filename, content)
        chunks = split_into_chunks(pages)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    document_id = str(uuid.uuid4())
    user_directory = UPLOAD_DIR / user["id"]
    user_directory.mkdir(parents=True, exist_ok=True)
    file_path = user_directory / f"{document_id}{extension}"
    file_path.write_bytes(content)
    try:
        index_document(user["id"], document_id, filename, chunks)
        with connect() as db:
            db.execute(
                """INSERT INTO documents
                   (id, user_id, name, file_path, file_type, page_count, extracted_text)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    document_id,
                    user["id"],
                    filename,
                    str(file_path),
                    extension.lstrip("."),
                    page_count,
                    "\n\n".join(page["text"] for page in pages),
                ),
            )
    except Exception:
        delete_document_chunks(user["id"], document_id)
        file_path.unlink(missing_ok=True)
        raise
    return {
        "id": document_id,
        "name": filename,
        "file_type": extension.lstrip("."),
        "page_count": page_count,
        "created_at": "just now",
    }


@app.get("/documents")
def list_documents(user=Depends(get_current_user)):
    with connect() as db:
        rows = db.execute(
            """SELECT id, name, file_type, page_count, created_at
               FROM documents WHERE user_id = ? ORDER BY created_at DESC""",
            (user["id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@app.get("/search")
def semantic_search(
    q: str = Query(min_length=1, max_length=1000),
    user=Depends(get_current_user),
):
    return [
        {
            "document_id": item["document_id"],
            "document_name": item["filename"],
            "page": item["page"],
            "excerpt": item["text"],
        }
        for item in search_documents(user["id"], q, limit=8)
    ]


@app.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: str, user=Depends(get_current_user)):
    document = _owned_document(user["id"], document_id)
    delete_document_chunks(user["id"], document_id)
    Path(document["file_path"]).unlink(missing_ok=True)
    with connect() as db:
        db.execute(
            "DELETE FROM documents WHERE id = ? AND user_id = ?",
            (document_id, user["id"]),
        )


@app.post("/chat")
def chat(payload: ChatRequest, user=Depends(get_current_user)):
    conversation_id = payload.conversation_id or str(uuid.uuid4())
    with connect() as db:
        history_rows = db.execute(
            """SELECT role, content FROM chat_messages
               WHERE user_id = ? AND conversation_id = ?
               ORDER BY id DESC LIMIT 10""",
            (user["id"], conversation_id),
        ).fetchall()
    history = [dict(row) for row in reversed(history_rows)]
    matches = search_documents(user["id"], payload.question)
    if not matches:
        answer = (
            "I couldn't find a sufficiently relevant answer in your uploaded documents. "
            "Try rephrasing the question or upload a document that covers this topic."
        )
    else:
        try:
            answer = answer_question(payload.question, matches, history)
        except RuntimeError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
    sources = []
    seen_sources = set()
    for item in matches:
        source_key = (item["document_id"], item["page"])
        if source_key not in seen_sources:
            sources.append(
                {
                    "document_id": item["document_id"],
                    "document_name": item["filename"],
                    "page": item["page"],
                }
            )
            seen_sources.add(source_key)
    with connect() as db:
        db.executemany(
            """INSERT INTO chat_messages
               (user_id, conversation_id, role, content, sources_json)
               VALUES (?, ?, ?, ?, ?)""",
            [
                (user["id"], conversation_id, "user", payload.question, "[]"),
                (user["id"], conversation_id, "assistant", answer, json.dumps(sources)),
            ],
        )
    return {"conversation_id": conversation_id, "answer": answer, "sources": sources}


@app.get("/chat/{conversation_id}")
def get_conversation(conversation_id: str, user=Depends(get_current_user)):
    with connect() as db:
        rows = db.execute(
            """SELECT role, content, sources_json, created_at FROM chat_messages
               WHERE user_id = ? AND conversation_id = ? ORDER BY id""",
            (user["id"], conversation_id),
        ).fetchall()
    return [
        {
            "role": row["role"],
            "content": row["content"],
            "sources": json.loads(row["sources_json"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


@app.get("/chat")
def list_conversations(user=Depends(get_current_user)):
    with connect() as db:
        rows = db.execute(
            """SELECT conversation_id, MIN(created_at) AS created_at,
                      MAX(id) AS latest_id
               FROM chat_messages WHERE user_id = ?
               GROUP BY conversation_id ORDER BY latest_id DESC""",
            (user["id"],),
        ).fetchall()
        result = []
        for row in rows:
            first = db.execute(
                """SELECT content FROM chat_messages
                   WHERE user_id = ? AND conversation_id = ? AND role = 'user'
                   ORDER BY id LIMIT 1""",
                (user["id"], row["conversation_id"]),
            ).fetchone()
            result.append(
                {
                    "conversation_id": row["conversation_id"],
                    "created_at": row["created_at"],
                    "title": first["content"][:80] if first else "New conversation",
                }
            )
    return result


@app.delete("/chat/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: str, user=Depends(get_current_user)):
    with connect() as db:
        db.execute(
            "DELETE FROM chat_messages WHERE user_id = ? AND conversation_id = ?",
            (user["id"], conversation_id),
        )


@app.post("/summarize")
def summarize(payload: SummaryRequest, user=Depends(get_current_user)):
    document = _owned_document(user["id"], payload.document_id)
    try:
        summary = summarize_text(document["name"], document["extracted_text"], payload.style)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"document_name": document["name"], "summary": summary}


@app.post("/compare")
def compare(payload: CompareRequest, user=Depends(get_current_user)):
    if payload.first_document_id == payload.second_document_id:
        raise HTTPException(status_code=422, detail="Choose two different documents")
    first = _owned_document(user["id"], payload.first_document_id)
    second = _owned_document(user["id"], payload.second_document_id)
    try:
        report = compare_texts(
            first["name"],
            first["extracted_text"],
            second["name"],
            second["extracted_text"],
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"first_document": first["name"], "second_document": second["name"], "report": report}


@app.post("/quiz")
def quiz(payload: QuizRequest, user=Depends(get_current_user)):
    document = _owned_document(user["id"], payload.document_id)
    try:
        questions = create_quiz(
            document["name"], document["extracted_text"], payload.question_count
        )
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return {"document_name": document["name"], "questions": questions}
