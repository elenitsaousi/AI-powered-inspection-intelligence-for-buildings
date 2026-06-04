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
    "capital planning",
    "capital reserve",
    "replacement reserve",
    "immediate repair",
    "short term repair",
    "building systems",
    "property improvements",
    "remaining useful life",
    "expected useful life",
    "opinions of cost",
    "system descriptions and observations",
)

OUT_OF_SCOPE_DOMAINS = (
    (
        "a grant or research funding proposal",
        (
            "horizon-msca",
            "proposal number",
            "proposal acronym",
            "model grant agreement",
            "funding & tenders portal",
            "ethics and security",
        ),
    ),
    (
        "an employment or services contract",
        (
            "τροποποιηση συμβασης",
            "σύμβαση ανάθεσης έργου",
            "εξωτερικός συνεργάτης",
            "αμοιβή εξωτερικού συνεργάτη",
            "οι συμβαλλόμενοι",
            "ειδικος λογαριασμος κονδυλιων ερευνας",
            "χαροκοπειο πανεπιστημιο",
            "employment agreement",
            "services agreement",
            "compensation payable",
        ),
    ),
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
    sample = "\n".join(page.text for page in pages).lower()[:250_000]
    inspection_hits = [signal for signal in INSPECTION_SIGNALS if signal in sample]
    out_of_scope_matches = [
        (domain, [signal for signal in signals if signal in sample])
        for domain, signals in OUT_OF_SCOPE_DOMAINS
    ]
    out_of_scope_matches = [
        (domain, hits) for domain, hits in out_of_scope_matches if len(hits) >= 2
    ]

    if out_of_scope_matches and not inspection_hits:
        domain, hits = max(out_of_scope_matches, key=lambda item: len(item[1]))
        examples = ", ".join(f"“{hit}”" for hit in hits[:3])
        return DocumentClassification(
            suitability="out_of_scope",
            reason=(
                f"This document does not appear to be a building condition report. "
                f"It appears to be {domain} because it contains {examples}."
            ),
        )
    if len(inspection_hits) >= 1:
        return DocumentClassification(
            suitability="inspection_report",
            reason=(
                "The document contains building condition, inspection, or capital "
                "planning language."
            ),
        )
    return DocumentClassification(
        suitability="inspection_report",
        reason=(
            "No clear unrelated-document signals were found, so the document was "
            "processed for human review."
        ),
    )
