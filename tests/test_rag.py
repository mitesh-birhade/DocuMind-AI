import json
import uuid

import chromadb
import pytest

from backend.documind import rag


def test_chroma_index_search_and_delete_are_user_scoped(monkeypatch):
    collection = chromadb.EphemeralClient().create_collection(
        name=f"test_{uuid.uuid4().hex}",
        metadata={"hnsw:space": "cosine"},
    )
    monkeypatch.setattr(rag, "_collection", lambda: collection)
    monkeypatch.setattr(rag, "_embed", lambda texts: [[1.0, 0.0] for _ in texts])
    chunks = [{"page": 2, "text": "relevant document passage"}]

    rag.index_document("user-1", "doc-1", "first.pdf", chunks)
    rag.index_document("user-2", "doc-2", "second.pdf", chunks)
    first_user_results = rag.search_documents("user-1", "question")

    assert [item["document_id"] for item in first_user_results] == ["doc-1"]
    rag.delete_document_chunks("user-1", "doc-1")

    assert rag.search_documents("user-1", "question") == []
    assert [item["document_id"] for item in rag.search_documents("user-2", "question")] == [
        "doc-2"
    ]


def test_semantic_search_limits_matches_and_respects_user_filter(monkeypatch):
    class FakeCollection:
        def count(self):
            return 12

        def query(self, **kwargs):
            assert kwargs["n_results"] == 5
            assert kwargs["where"] == {"user_id": "user-1"}
            return {
                "documents": [["relevant excerpt", "unrelated excerpt"]],
                "metadatas": [
                    [
                        {
                            "filename": "guide.pdf",
                            "document_id": "doc-1",
                            "page": 4,
                        },
                        {
                            "filename": "other.pdf",
                            "document_id": "doc-2",
                            "page": 1,
                        },
                    ]
                ],
                "distances": [[0.22, 1.4]],
            }

    monkeypatch.setattr(rag, "_collection", lambda: FakeCollection())
    monkeypatch.setattr(rag, "_embed", lambda texts: [[0.1, 0.2]])

    results = rag.search_documents("user-1", "query")

    assert results == [
        {
            "text": "relevant excerpt",
            "filename": "guide.pdf",
            "document_id": "doc-1",
            "page": 4,
            "distance": 0.22,
        }
    ]


def test_quiz_requires_four_options_and_requested_question_count(monkeypatch):
    questions = [
        {
            "question": f"Question {number}",
            "options": {"A": "one", "B": "two", "C": "three", "D": "four"},
            "answer": "A",
            "explanation": "The text supports option A.",
        }
        for number in range(3)
    ]
    monkeypatch.setattr(rag, "_ask_model", lambda prompt, temperature=0.2: json.dumps(questions))

    result = rag.create_quiz("notes.txt", "document text", 3)

    assert len(result) == 3
    assert all(len(item["options"]) == 4 for item in result)

    monkeypatch.setattr(rag, "_ask_model", lambda prompt, temperature=0.2: "[]")
    with pytest.raises(RuntimeError, match="requested number"):
        rag.create_quiz("notes.txt", "document text", 3)
