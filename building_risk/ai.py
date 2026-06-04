from __future__ import annotations

import os
import re

from building_risk.db import Database
from building_risk.models import Answer, Citation, Defect, DefectList, Page

DEFECT_PATTERNS = {
    "structural_crack": ("crack", "fracture"),
    "water_ingress": ("water ingress", "water infiltration", "leak", "damp"),
    "corrosion": ("corrosion", "rust"),
    "concrete_spalling": ("spalling", "delamination"),
    "fire_safety": ("fire door", "fire stopping", "fire safety"),
}

SEVERITY_WORDS = {
    "critical": ("immediate", "dangerous", "critical", "unsafe"),
    "high": ("urgent", "significant", "severe", "major"),
    "medium": ("moderate", "repair", "investigate"),
    "low": ("minor", "monitor", "cosmetic"),
}


def extract_defects(pages: list[Page]) -> list[Defect]:
    if os.getenv("OPENAI_API_KEY"):
        try:
            return _extract_with_openai(pages)
        except Exception:
            # The deterministic path keeps the review workflow available if the API fails.
            pass
    return _extract_with_rules(pages)


def _extract_with_openai(pages: list[Page]) -> list[Defect]:
    from openai import OpenAI

    client = OpenAI()
    report_text = "\n\n".join(
        f"[PAGE {page.page_number}]\n{page.text}" for page in pages
    )
    completion = client.chat.completions.parse(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[
            {
                "role": "system",
                "content": (
                    "Extract only explicitly stated building defects. Preserve a short "
                    "verbatim source quote, page number, location, recommended action, "
                    "and cautious severity. Do not invent missing facts."
                ),
            },
            {"role": "user", "content": report_text[:100_000]},
        ],
        response_format=DefectList,
    )
    parsed = completion.choices[0].message.parsed
    if not parsed:
        return []
    valid = []
    page_text = {page.page_number: page.text for page in pages}
    for defect in parsed.defects:
        if defect.source_quote in page_text.get(defect.source_page, ""):
            valid.append(defect)
    return valid


def _extract_with_rules(pages: list[Page]) -> list[Defect]:
    defects: list[Defect] = []
    seen: set[tuple[int, str, str]] = set()
    for page in pages:
        sentences = re.split(r"(?<=[.!?])\s+|\n+", page.text)
        for sentence in sentences:
            normalized = sentence.lower()
            category = next(
                (
                    name
                    for name, keywords in DEFECT_PATTERNS.items()
                    if any(keyword in normalized for keyword in keywords)
                ),
                None,
            )
            if not category:
                continue
            severity = next(
                (
                    value
                    for value, keywords in SEVERITY_WORDS.items()
                    if any(keyword in normalized for keyword in keywords)
                ),
                "medium",
            )
            location_match = re.search(
                r"\b(?:at|on|in|to)\s+the\s+([a-z][a-z \-]{2,40})", normalized
            )
            location = (
                location_match.group(1).strip(" .,:;")
                if location_match
                else "Not stated"
            )
            key = (page.page_number, category, "")
            if key in seen:
                continue
            seen.add(key)
            defects.append(
                Defect(
                    category=category,
                    description=sentence.strip(),
                    location=location.title(),
                    severity=severity,
                    recommended_action=_recommended_action(category),
                    source_page=page.page_number,
                    source_quote=sentence.strip(),
                    confidence=0.62,
                )
            )
    return defects


def _recommended_action(category: str) -> str:
    return {
        "structural_crack": "Review crack geometry and determine whether monitoring or repair is required.",
        "water_ingress": "Identify the moisture source and repair the affected envelope element.",
        "corrosion": "Assess section loss, treat corrosion, and protect exposed metal.",
        "concrete_spalling": "Inspect reinforcement condition and repair defective concrete.",
        "fire_safety": "Escalate for fire safety review and remedial action.",
    }.get(category, "Review during the next inspection.")


def answer_question(question: str, report_id: int, db: Database) -> Answer:
    pages = db.search_pages(report_id, question)
    if not pages:
        return Answer(
            text="I could not find evidence in this report to answer that question.",
            citations=[],
        )
    citations = [
        Citation(page=row["page_number"], quote=_best_quote(row["text"], question))
        for row in pages
    ]
    if os.getenv("OPENAI_API_KEY"):
        try:
            return _answer_with_openai(question, citations)
        except Exception:
            pass
    return Answer(
        text=(
            "The report contains relevant evidence on the cited page(s). Review these "
            "passages before making a technical decision."
        ),
        citations=citations,
    )


def _answer_with_openai(question: str, citations: list[Citation]) -> Answer:
    from openai import OpenAI

    context = "\n\n".join(
        f"[PAGE {item.page}] {item.quote}" for item in citations
    )
    response = OpenAI().responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        instructions=(
            "Answer only from the supplied report evidence. Cite pages in square "
            "brackets, state uncertainty, and do not make compliance determinations."
        ),
        input=f"Question: {question}\n\nEvidence:\n{context}",
    )
    return Answer(text=response.output_text, citations=citations)


def _best_quote(text: str, question: str) -> str:
    terms = {term.lower() for term in question.split() if len(term) > 3}
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    ranked = sorted(
        (sentence.strip() for sentence in sentences if sentence.strip()),
        key=lambda sentence: sum(term in sentence.lower() for term in terms),
        reverse=True,
    )
    return ranked[0][:500] if ranked else text[:500]
