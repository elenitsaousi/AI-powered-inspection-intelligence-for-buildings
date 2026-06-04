from __future__ import annotations

import io
import re

from pypdf import PdfReader

from building_risk.models import DocumentClassification, Page

INSPECTION_SIGNALS = (
    "building condition assessment",
    "facility condition assessment",
    "property condition assessment",
    "condition assessment report",
    "inspection report",
    "defect report",
    "roof condition",
    "site inspection",
    "visual inspection",
    "defects observed",
    "defect observations",
    "water infiltration",
    "concrete spalling",
    "structural crack",
)

OUT_OF_SCOPE_SIGNALS = (
    "horizon-msca",
    "proposal number",
    "proposal acronym",
    "model grant agreement",
    "funding & tenders portal",
    "type of action",
    "participants",
    "budget",
    "ethics and security",
)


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


def classify_document(pages: list[Page]) -> DocumentClassification:
    sample = "\n".join(page.text for page in pages[:10]).lower()
    inspection_hits = [signal for signal in INSPECTION_SIGNALS if signal in sample]
    out_of_scope_hits = [signal for signal in OUT_OF_SCOPE_SIGNALS if signal in sample]

    if len(out_of_scope_hits) >= 2 and len(out_of_scope_hits) > len(inspection_hits):
        return DocumentClassification(
            suitability="out_of_scope",
            reason=(
                "This document appears to be a proposal or administrative document, "
                "not a building inspection or condition assessment report."
            ),
        )
    if len(inspection_hits) >= 1:
        return DocumentClassification(
            suitability="inspection_report",
            reason=(
                "The document contains building inspection or condition assessment "
                "language."
            ),
        )
    return DocumentClassification(
        suitability="uncertain",
        reason=(
            "The document type could not be confirmed automatically. Review the "
            "extracted text and results before relying on the assessment."
        ),
    )
