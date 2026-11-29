import io
import zipfile
from pathlib import Path

import pymupdf as fitz
from docx import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError


def extract_document(filename: str, content: bytes):
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise ValueError("The uploaded file is not a valid PDF.")
        pages = []
        try:
            with fitz.open(stream=content, filetype="pdf") as pdf:
                for page_number, page in enumerate(pdf, start=1):
                    text = page.get_text("text").strip()
                    if text:
                        pages.append({"page": page_number, "text": text})
                page_count = len(pdf)
        except fitz.FileDataError as error:
            raise ValueError("The uploaded PDF could not be opened.") from error
    elif suffix == ".docx":
        if not zipfile.is_zipfile(io.BytesIO(content)):
            raise ValueError("The uploaded file is not a valid DOCX document.")
        try:
            document = WordDocument(io.BytesIO(content))
        except (PackageNotFoundError, XMLSyntaxError, ValueError, zipfile.BadZipFile) as error:
            raise ValueError("The uploaded DOCX document could not be read.") from error
        text = "\n".join(
            paragraph.text.strip()
            for paragraph in document.paragraphs
            if paragraph.text.strip()
        )
        pages = [{"page": 1, "text": text}] if text else []
        page_count = 1
    elif suffix == ".txt":
        try:
            text = content.decode("utf-8-sig").strip()
        except UnicodeDecodeError as error:
            raise ValueError("Text files must use UTF-8 encoding.") from error
        pages = [{"page": 1, "text": text}] if text else []
        page_count = 1
    else:
        raise ValueError("Only PDF, DOCX and TXT documents are supported.")

    if not pages:
        raise ValueError("No readable text was found in the document.")
    return pages, page_count


def split_into_chunks(pages, chunk_size=1000, overlap=150):
    chunks = []
    for page in pages:
        text = " ".join(page["text"].split())
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            if end < len(text):
                boundary = text.rfind(" ", start + chunk_size // 2, end)
                if boundary > start:
                    end = boundary
            excerpt = text[start:end].strip()
            if excerpt:
                chunks.append({"page": int(page["page"]), "text": excerpt})
            if end >= len(text):
                break
            start = max(start + 1, end - overlap)
    return chunks
