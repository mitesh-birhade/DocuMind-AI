import pymupdf as fitz
import pytest

from backend.documind.documents import extract_document, split_into_chunks


def test_pdf_extraction_preserves_original_page_numbers():
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "First page")
    pdf.new_page()
    pdf.new_page().insert_text((72, 72), "Third page")
    content = pdf.tobytes()
    pdf.close()

    pages, page_count = extract_document("notes.pdf", content)

    assert page_count == 3
    assert [page["page"] for page in pages] == [1, 3]
    assert pages[1]["text"] == "Third page"


def test_chunking_keeps_page_metadata_and_overlapping_context():
    chunks = split_into_chunks(
        [{"page": 7, "text": " ".join(f"word{i}" for i in range(300))}],
        chunk_size=100,
        overlap=20,
    )

    assert len(chunks) > 1
    assert all(chunk["page"] == 7 for chunk in chunks)
    assert all(chunk["text"] for chunk in chunks)
    assert chunks[0]["text"].split()[-1] in chunks[1]["text"].split()


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("bad.pdf", b"not a pdf", "valid PDF"),
        ("bad.txt", b"\xff", "UTF-8"),
        ("bad.docx", b"not a zip file", "valid DOCX"),
    ],
)
def test_rejects_malformed_uploads(filename, content, message):
    with pytest.raises(ValueError, match=message):
        extract_document(filename, content)
