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


def test_rules_extract_pca_deferred_maintenance_cost_table(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "rules")
    page = Page(
        page_number=59,
        text=(
            "OPINION OF PROBABLE COSTS TO REMEDY PHYSICAL DEFICIENCIES - "
            "DEFERRED MAINTENANCE TABLE\n"
            "ITEM QUANTITY UNIT UNIT COST IMMEDIATE COSTS SHORT TERM COSTS COMMENTS\n"
            "Structural elements - fireproofing 1 LS $5,000.00 $5,000 "
            "Spot-repair missing/damaged spray-applied fireproofing on structural steel\n"
            "Roof 1 LS $2,500.00 $2,500.00 Per Roofing sub-specialist\n"
            "Mechanical 1 LS $25,000.00 $25,000.00 Per MEP sub-specialist\n"
            "ESTIMATED COST $52,000 $0"
        ),
    )

    findings = ai.extract_defects([page])

    assert {finding.category for finding in findings} >= {
        "structural",
        "roofing",
        "mechanical",
    }
    assert sum(finding.estimated_cost or 0 for finding in findings) == 32_500
    assert all(finding.cost_type == "immediate" for finding in findings)


def test_relevant_pages_prioritize_pca_cost_tables():
    pages = [
        Page(page_number=number, text="General report appendix text.")
        for number in range(1, 30)
    ]
    pages.append(
        Page(
            page_number=59,
            text="Physical deficiencies deferred maintenance immediate costs repair.",
        )
    )

    selected = ai._relevant_pages(pages, limit=3)

    assert 59 in [page.page_number for page in selected]


def test_rules_extract_fca_project_summary_rows(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "rules")
    page = Page(
        page_number=3,
        text=(
            "Project Summary Construction System Good Fair Poor Action Immediate "
            "Short Term Over Term Years 1-10\n"
            "3.1.2 Site Access, Parking, Pavement X Refurbish $16,000 $278,400\n"
            "3.1.3 Sidewalks, Curbing, Site Steps, and Ramps X X Repair $1,100\n"
            "3.2.4 Roof Systems X X Replace $47,488\n"
        ),
    )

    findings = ai.extract_defects([page])

    assert {finding.category for finding in findings} >= {"site", "roofing"}
    assert sum(finding.estimated_cost or 0 for finding in findings) == 64_588
    parking = next(finding for finding in findings if "Parking" in finding.location)
    assert parking.cost_type == "short_term"
