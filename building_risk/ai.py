from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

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

EXTRACTION_INSTRUCTIONS = (
    "Extract only explicitly stated building defects. Preserve a short verbatim "
    "source quote, page number, location, recommended action, and cautious severity. "
    "Do not invent missing facts."
)

ANSWER_INSTRUCTIONS = (
    "Answer only from the supplied report evidence. Cite pages in square brackets, "
    "state uncertainty, and do not make compliance determinations."
)

SUMMARY_INSTRUCTIONS = (
    "Summarize the supplied report page in 3 to 5 concise bullet points. State only "
    "what is present on the page, preserve important technical terms, and do not "
    "invent conclusions."
)


def get_ai_provider() -> str:
    provider = os.getenv("AI_PROVIDER", "ollama").strip().lower()
    if provider not in {"ollama", "openai", "rules"}:
        raise ValueError("AI_PROVIDER must be one of: ollama, openai, rules")
    return provider


def extract_defects(pages: list[Page]) -> list[Defect]:
    provider = get_ai_provider()
    if provider == "ollama":
        try:
            return _extract_with_ollama(pages)
        except Exception:
            # The deterministic path keeps the review workflow available if Ollama fails.
            pass
    elif provider == "openai" and os.getenv("OPENAI_API_KEY"):
        try:
            return _extract_with_openai(pages)
        except Exception:
            # The deterministic path keeps the review workflow available if the API fails.
            pass
    return _extract_with_rules(pages)


def _extract_with_ollama(pages: list[Page]) -> list[Defect]:
    report_text = _report_text(pages)
    content = _ollama_chat(
        messages=[
            {"role": "system", "content": EXTRACTION_INSTRUCTIONS},
            {
                "role": "user",
                "content": (
                    "Return JSON matching this schema:\n"
                    f"{json.dumps(DefectList.model_json_schema())}"
                    f"\n\nReport:\n{report_text}"
                ),
            },
        ],
        response_format=DefectList.model_json_schema(),
    )
    return _validated_defects(DefectList.model_validate_json(content).defects, pages)


def _extract_with_openai(pages: list[Page]) -> list[Defect]:
    from openai import OpenAI

    client = OpenAI()
    report_text = _report_text(pages)
    completion = client.chat.completions.parse(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        messages=[
            {"role": "system", "content": EXTRACTION_INSTRUCTIONS},
            {"role": "user", "content": report_text[:100_000]},
        ],
        response_format=DefectList,
    )
    parsed = completion.choices[0].message.parsed
    if not parsed:
        return []
    return _validated_defects(parsed.defects, pages)


def _report_text(pages: list[Page]) -> str:
    return "\n\n".join(f"[PAGE {page.page_number}]\n{page.text}" for page in pages)[
        :100_000
    ]


def _validated_defects(defects: list[Defect], pages: list[Page]) -> list[Defect]:
    page_text = {
        page.page_number: _normalize_evidence(page.text)
        for page in pages
    }
    valid = []
    for defect in defects:
        if _normalize_evidence(defect.source_quote) in page_text.get(
            defect.source_page, ""
        ):
            valid.append(defect)
    return valid


def _normalize_evidence(text: str) -> str:
    return " ".join(text.split())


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


def answer_question(
    question: str, report_id: int, db: Database, perspective: str | None = None
) -> Answer:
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
    perspective_instruction = (
        f" Frame the answer for a {perspective}, while preserving the same evidence "
        "and limitations."
        if perspective
        else ""
    )
    provider = get_ai_provider()
    if provider == "ollama":
        try:
            return _answer_with_ollama(question, citations, perspective_instruction)
        except Exception:
            pass
    elif provider == "openai" and os.getenv("OPENAI_API_KEY"):
        try:
            return _answer_with_openai(question, citations, perspective_instruction)
        except Exception:
            pass
    return Answer(
        text=(
            "The report contains relevant evidence on the cited page(s). Review these "
            "passages before making a technical decision."
        ),
        citations=citations,
    )


def summarize_page(page: Page) -> str:
    provider = get_ai_provider()
    if provider == "ollama":
        try:
            return _limit_summary(
                _ollama_chat(
                    messages=[
                        {"role": "system", "content": SUMMARY_INSTRUCTIONS},
                        {
                            "role": "user",
                            "content": f"[PAGE {page.page_number}]\n{page.text[:20_000]}",
                        },
                    ]
                )
            )
        except Exception:
            pass
    elif provider == "openai" and os.getenv("OPENAI_API_KEY"):
        try:
            from openai import OpenAI

            response = OpenAI().responses.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                instructions=SUMMARY_INSTRUCTIONS,
                input=f"[PAGE {page.page_number}]\n{page.text[:20_000]}",
            )
            return _limit_summary(response.output_text)
        except Exception:
            pass
    return _summarize_with_rules(page.text)


def _limit_summary(summary: str) -> str:
    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    bullet_lines = [line for line in lines if line.startswith(("-", "*"))]
    if len(bullet_lines) > 5:
        return "\n".join(bullet_lines[:5])
    return summary.strip()


def _summarize_with_rules(text: str) -> str:
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
        if len(sentence.strip()) > 20
    ]
    if not sentences:
        return "No readable page content was available to summarize."
    return "\n".join(f"- {sentence[:300]}" for sentence in sentences[:4])


def _answer_with_ollama(
    question: str, citations: list[Citation], perspective_instruction: str = ""
) -> Answer:
    context = _citation_context(citations)
    content = _ollama_chat(
        messages=[
            {
                "role": "system",
                "content": ANSWER_INSTRUCTIONS + perspective_instruction,
            },
            {"role": "user", "content": f"Question: {question}\n\nEvidence:\n{context}"},
        ]
    )
    return Answer(text=content, citations=citations)


def _answer_with_openai(
    question: str, citations: list[Citation], perspective_instruction: str = ""
) -> Answer:
    from openai import OpenAI

    context = _citation_context(citations)
    response = OpenAI().responses.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        instructions=ANSWER_INSTRUCTIONS + perspective_instruction,
        input=f"Question: {question}\n\nEvidence:\n{context}",
    )
    return Answer(text=response.output_text, citations=citations)


def _citation_context(citations: list[Citation]) -> str:
    return "\n\n".join(f"[PAGE {item.page}] {item.quote}" for item in citations)


def _ollama_chat(
    messages: list[dict[str, str]], response_format: dict | None = None
) -> str:
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    payload: dict = {
        "model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b-instruct"),
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0},
    }
    if response_format:
        payload["format"] = response_format

    request = Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    timeout = float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "120"))
    try:
        with urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Ollama request failed: {exc}") from exc

    content = body.get("message", {}).get("content")
    if not content:
        raise RuntimeError("Ollama returned an empty response.")
    return content


def _best_quote(text: str, question: str) -> str:
    terms = {term.lower() for term in question.split() if len(term) > 3}
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    ranked = sorted(
        (sentence.strip() for sentence in sentences if sentence.strip()),
        key=lambda sentence: sum(term in sentence.lower() for term in terms),
        reverse=True,
    )
    return ranked[0][:500] if ranked else text[:500]
