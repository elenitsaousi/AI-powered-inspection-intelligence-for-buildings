from __future__ import annotations

import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from building_risk.models import Defect, DefectList, Page

DEFECT_PATTERNS = {
    "structural_crack": ("crack", "fracture"),
    "structural": ("structural deficiency", "structural damage", "fireproofing"),
    "water_ingress": ("water ingress", "water infiltration", "leak", "damp"),
    "corrosion": ("corrosion", "rust"),
    "concrete_spalling": ("spalling", "delamination"),
    "fire_safety": ("fire door", "fire stopping", "fire safety", "fire/life-safety"),
    "building_envelope": ("façade", "facade", "building envelope"),
    "roofing": ("roof", "roofing"),
    "mechanical": ("mechanical", "hvac"),
    "plumbing": ("plumbing",),
    "electrical": ("electrical",),
    "vertical_transportation": ("elevator", "lift"),
    "accessibility": ("ada", "accessibility"),
    "site": ("parking", "pavement", "sidewalk"),
    "interior": ("interior finish", "interior finishes"),
}

SEVERITY_WORDS = {
    "critical": ("immediate", "dangerous", "critical", "unsafe"),
    "high": ("urgent", "significant", "severe", "major"),
    "medium": ("moderate", "repair", "investigate"),
    "low": ("minor", "monitor", "cosmetic"),
}

EXTRACTION_INSTRUCTIONS = (
    "You extract actionable building condition findings for an asset manager from "
    "inspection reports, Property Condition Assessments (PCA), Facility Condition "
    "Assessments (FCA), and specialist reports. Findings include explicitly stated "
    "defects, physical deficiencies, deferred maintenance, damaged or missing "
    "components, non-compliance, and recommended repairs or replacements. Include "
    "estimated immediate, short-term, or capital reserve costs when explicitly "
    "stated. Preserve a short verbatim source quote and its page number. Use cautious "
    "severity, use 'Not stated' for missing location, and never invent facts. Do not "
    "extract generic scope descriptions, definitions, or statements that say no "
    "deficiency was observed."
)

RELEVANT_PAGE_SIGNALS = (
    "physical deficien",
    "deferred maintenance",
    "immediate cost",
    "short term cost",
    "capital replacement",
    "reserve schedule",
    "recommend",
    "repair",
    "replace",
    "damaged",
    "missing",
    "defect",
    "poor condition",
    "fair condition",
    "non-compliance",
    "estimated cost",
    "project summary",
    "refurbish",
)

NON_FINDING_SIGNALS = (
    "no concerns",
    "no deficiencies",
    "no deficiency",
    "no significant",
    "no evidence of",
    "not observed",
    "not identified",
    "appeared to be in good condition",
    "appear to be in good to fair",
    "appeared to be in good to fair",
    "noted to be compliant",
    "maintained under an annual service",
)

ACTIONABLE_SIGNALS = (
    "observed",
    "identified",
    "noted",
    "damaged",
    "missing",
    "deficien",
    "deferred maintenance",
    "repair",
    "replace",
    "recommend",
    "non-compliance",
    "noncompliance",
    "poor condition",
    "fair condition",
    "unsafe",
    "hazard",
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
    rules = _extract_with_rules(pages)
    provider = get_ai_provider()
    if provider == "ollama":
        try:
            return _merge_defects(_extract_with_ollama(pages), rules)
        except Exception:
            # The deterministic path keeps the review workflow available if Ollama fails.
            pass
    elif provider == "openai" and os.getenv("OPENAI_API_KEY"):
        try:
            return _merge_defects(_extract_with_openai(pages), rules)
        except Exception:
            # The deterministic path keeps the review workflow available if the API fails.
            pass
    return rules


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
    selected = _relevant_pages(pages)
    return "\n\n".join(
        f"[PAGE {page.page_number}]\n{page.text}" for page in selected
    )[:100_000]


def _relevant_pages(pages: list[Page], limit: int = 24) -> list[Page]:
    scored = []
    for page in pages:
        normalized = page.text.lower()
        score = sum(normalized.count(signal) for signal in RELEVANT_PAGE_SIGNALS)
        if page.page_number <= 5:
            score += 2
        scored.append((score, page.page_number, page))
    selected = sorted(scored, key=lambda item: (-item[0], item[1]))[:limit]
    return [item[2] for item in sorted(selected, key=lambda item: item[1])]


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


def _merge_defects(primary: list[Defect], fallback: list[Defect]) -> list[Defect]:
    merged: list[Defect] = []
    seen: set[tuple[int, str, str]] = set()
    for defect in primary + fallback:
        key = (
            defect.source_page,
            defect.category,
            _normalize_evidence(defect.source_quote).lower(),
        )
        if key not in seen:
            seen.add(key)
            merged.append(defect)
    return merged


def _normalize_evidence(text: str) -> str:
    return " ".join(text.split())


def _extract_with_rules(pages: list[Page]) -> list[Defect]:
    defects: list[Defect] = []
    seen: set[tuple[int, str, str]] = set()
    seen_costs: set[tuple[str, float, str]] = set()
    for page in pages:
        for finding in _extract_cost_table_findings(page, seen):
            cost_key = (
                finding.category,
                finding.estimated_cost or 0,
                finding.cost_type,
            )
            if cost_key not in seen_costs:
                seen_costs.add(cost_key)
                defects.append(finding)
        for finding in _extract_project_summary_findings(page, seen):
            cost_key = (
                finding.category,
                finding.estimated_cost or 0,
                finding.cost_type,
            )
            if cost_key not in seen_costs:
                seen_costs.add(cost_key)
                defects.append(finding)
        sentences = re.split(r"(?<=[.!?])\s+|\n+", page.text)
        for sentence in sentences:
            normalized = sentence.lower()
            if any(signal in normalized for signal in NON_FINDING_SIGNALS):
                continue
            if "..." in sentence or not any(
                signal in normalized for signal in ACTIONABLE_SIGNALS
            ):
                continue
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


def _extract_cost_table_findings(
    page: Page, seen: set[tuple[int, str, str]]
) -> list[Defect]:
    normalized_page = page.text.lower()
    if not any(
        signal in normalized_page
        for signal in ("physical deficien", "deferred maintenance", "immediate costs")
    ):
        return []

    findings = []
    row_pattern = re.compile(
        r"^([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ /&()\-]+?)\s+\d[\d,]*(?:\.\d+)?\s+"
        r"(?:LS|EA|SF|LF)\s+(.+)$",
        re.IGNORECASE,
    )
    for line in page.text.splitlines():
        match = row_pattern.match(line.strip())
        if not match:
            continue
        label, remainder = match.groups()
        amounts = re.findall(r"\$(\d[\d,]*(?:\.\d{1,2})?)", remainder)
        if not amounts:
            continue
        # The first amount is commonly unit cost; the second is the immediate total.
        amount = amounts[1] if len(amounts) > 1 else amounts[0]
        comments = re.sub(r"(?:\$\d[\d,]*(?:\.\d{1,2})?\s*)+", "", remainder)
        category = _category_for_label(label)
        key = (page.page_number, category, line.strip().lower())
        if key in seen:
            continue
        seen.add(key)
        seen.add((page.page_number, category, ""))
        action = comments.strip(" .,-") or _recommended_action(category)
        findings.append(
            Defect(
                category=category,
                description=f"{label} is listed as a physical deficiency or deferred maintenance item.",
                location=label.title(),
                severity="high" if float(amount.replace(",", "")) >= 20_000 else "medium",
                recommended_action=action,
                source_page=page.page_number,
                source_quote=line.strip(),
                confidence=0.9,
                estimated_cost=float(amount.replace(",", "")),
                cost_type="immediate",
            )
        )
    return findings


def _extract_project_summary_findings(
    page: Page, seen: set[tuple[int, str, str]]
) -> list[Defect]:
    normalized_page = page.text.lower()
    if "project summary" not in normalized_page or not any(
        signal in normalized_page
        for signal in ("immediate", "short term", "years 1-10", "capital")
    ):
        return []

    findings = []
    flattened = " ".join(page.text.split())
    row_pattern = re.compile(
        r"(\d+(?:\.\d+)+)\s+(.+?)(?=\s+\d+(?:\.\d+)+\s+|\s+Totals\b|$)",
        re.IGNORECASE,
    )
    for match in row_pattern.finditer(flattened):
        _, row = match.groups()
        action_match = re.search(
            r"\b(Repair|Replace|Refurbish)(?:/\s*Refurbish)?\b", row, re.IGNORECASE
        )
        if not action_match:
            continue
        label = re.sub(
            r"(?:\s+(?:X|NA))+\s*$", "", row[: action_match.start()]
        ).strip()
        action = action_match.group(1)
        remainder = row[action_match.end() :]
        amounts = re.findall(r"\$(\d[\d,]*(?:\.\d{1,2})?)", remainder)
        if not amounts:
            continue
        amount = float(amounts[0].replace(",", ""))
        category = _category_for_label(label)
        quote = match.group(0).strip()
        key = (page.page_number, category, quote.lower())
        if key in seen:
            continue
        seen.add(key)
        findings.append(
            Defect(
                category=category,
                description=f"{label} is listed for {action.lower()} in the project summary.",
                location=label.strip(),
                severity="high" if amount >= 20_000 else "medium",
                recommended_action=f"{action.title()} {label.strip()}.",
                source_page=page.page_number,
                source_quote=quote,
                confidence=0.88,
                estimated_cost=amount,
                cost_type="short_term" if len(amounts) > 1 else "not_stated",
            )
        )
    return findings


def _category_for_label(label: str) -> str:
    normalized = label.lower()
    if "fireproofing" in normalized:
        return "structural"
    if "façade" in normalized or "facade" in normalized:
        return "building_envelope"
    if "cladding" in normalized or "door" in normalized or "window" in normalized:
        return "building_envelope"
    if "roof" in normalized:
        return "roofing"
    if "mechanical" in normalized:
        return "mechanical"
    if "hvac" in normalized:
        return "mechanical"
    if "plumbing" in normalized:
        return "plumbing"
    if "electrical" in normalized:
        return "electrical"
    if "elevator" in normalized:
        return "vertical_transportation"
    if "fire" in normalized:
        return "fire_safety"
    if any(term in normalized for term in ("parking", "pavement", "sidewalk", "curbing")):
        return "site"
    if "tenant" in normalized or "finish" in normalized:
        return "interior"
    return "other"


def _recommended_action(category: str) -> str:
    return {
        "structural_crack": "Review crack geometry and determine whether monitoring or repair is required.",
        "structural": "Review the structural deficiency and complete the recommended repair.",
        "water_ingress": "Identify the moisture source and repair the affected envelope element.",
        "corrosion": "Assess section loss, treat corrosion, and protect exposed metal.",
        "concrete_spalling": "Inspect reinforcement condition and repair defective concrete.",
        "fire_safety": "Escalate for fire safety review and remedial action.",
        "building_envelope": "Review and repair the affected building envelope component.",
        "roofing": "Inspect the roof system and complete the recommended repair.",
        "mechanical": "Review the mechanical system and complete the recommended work.",
        "plumbing": "Review the plumbing system and complete the recommended work.",
        "electrical": "Review the electrical system and complete the recommended work.",
        "vertical_transportation": "Review the elevator system and complete the recommended work.",
        "accessibility": "Review the accessibility deficiency and complete corrective work.",
        "site": "Review the site deficiency and complete corrective work.",
        "interior": "Review the interior deficiency and complete corrective work.",
    }.get(category, "Review during the next inspection.")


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
