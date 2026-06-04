from __future__ import annotations

import io
import re

from pypdf import PdfReader

from building_risk.models import Page


def clean_text(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pages(filename: str, content: bytes) -> list[Page]:
    suffix = filename.lower().rsplit(".", 1)[-1]
    if suffix == "pdf":
        reader = PdfReader(io.BytesIO(content))
        pages = [
            Page(page_number=index, text=clean_text(page.extract_text() or ""))
            for index, page in enumerate(reader.pages, start=1)
        ]
    elif suffix == "txt":
        text = content.decode("utf-8")
        raw_pages = re.split(r"\n\s*---\s*PAGE\s+\d+\s*---\s*\n", text)
        pages = [
            Page(page_number=index, text=clean_text(page))
            for index, page in enumerate(raw_pages, start=1)
            if clean_text(page)
        ]
    else:
        raise ValueError("Only PDF and UTF-8 text reports are supported.")

    if not pages or not any(page.text for page in pages):
        raise ValueError(
            "No readable text was found. This may be a scanned PDF requiring OCR."
        )
    return pages

