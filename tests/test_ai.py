import json

from building_risk import ai
from building_risk.models import Page


def test_ollama_structured_extraction_is_validated(monkeypatch):
    quote = "Significant water infiltration was observed at the roof membrane."
    response = {
        "defects": [
            {
                "category": "water_ingress",
                "description": quote,
                "location": "Roof membrane",
                "severity": "high",
                "recommended_action": "Investigate and repair.",
                "source_page": 1,
                "source_quote": quote,
                "confidence": 0.9,
            },
            {
                "category": "corrosion",
                "description": "Unsupported defect.",
                "location": "Balcony",
                "severity": "medium",
                "recommended_action": "Review.",
                "source_page": 1,
                "source_quote": "This quote does not exist.",
                "confidence": 0.5,
            },
        ]
    }
    monkeypatch.setattr(ai, "_ollama_chat", lambda **_: json.dumps(response))

    page_text = "Significant water infiltration was observed\nat the roof membrane."
    defects = ai._extract_with_ollama([Page(page_number=1, text=page_text)])

    assert len(defects) == 1
    assert defects[0].category == "water_ingress"


def test_rules_provider_does_not_call_ollama(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "rules")
    monkeypatch.setattr(
        ai,
        "_extract_with_ollama",
        lambda _: (_ for _ in ()).throw(AssertionError("Ollama should not be called")),
    )

    defects = ai.extract_defects(
        [Page(page_number=1, text="Minor crack was observed on the facade.")]
    )

    assert defects[0].category == "structural_crack"


def test_rules_provider_summarizes_page_without_network(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "rules")

    summary = ai.summarize_page(
        Page(
            page_number=1,
            text=(
                "The roof membrane was inspected during dry weather. "
                "Water infiltration was observed near the north parapet. "
                "Local repair is recommended before heavy rainfall."
            ),
        )
    )

    assert "Water infiltration" in summary
    assert summary.startswith("- ")


def test_page_summary_is_limited_to_five_bullets():
    summary = "\n".join(f"- Point {index}" for index in range(1, 8))

    limited = ai._limit_summary(summary)

    assert limited.count("\n") == 4
    assert "Point 5" in limited
    assert "Point 6" not in limited
