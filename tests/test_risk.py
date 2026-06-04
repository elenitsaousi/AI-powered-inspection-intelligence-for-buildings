from building_risk.models import Defect
from building_risk.risk import (
    assess_report,
    insurer_signal_counts,
    maintenance_action_queue,
)


def make_defect(category: str, severity: str) -> Defect:
    return Defect(
        category=category,
        description="Observed defect.",
        location="Roof",
        severity=severity,
        recommended_action="Review the defect.",
        source_page=1,
        source_quote="Observed defect.",
    )


def test_assessment_is_explainable_and_bounded():
    defects = [
        make_defect("structural_crack", "critical"),
        make_defect("fire_safety", "critical"),
    ]

    assessment = assess_report(defects)

    assert assessment.score == 100
    assert assessment.priority == "critical"
    assert len(assessment.reasons) == 2


def test_maintenance_queue_prioritizes_open_urgent_actions():
    defects = [
        {
            "severity": "medium",
            "confidence": 0.9,
            "review_status": "unreviewed",
            "category": "water_ingress",
        },
        {
            "severity": "critical",
            "confidence": 0.8,
            "review_status": "confirmed",
            "category": "fire_safety",
        },
        {
            "severity": "critical",
            "confidence": 0.9,
            "review_status": "rejected",
            "category": "structural_crack",
        },
    ]

    queue = maintenance_action_queue(defects)

    assert [defect["category"] for defect in queue] == [
        "fire_safety",
        "water_ingress",
    ]


def test_insurer_signals_exclude_rejected_findings():
    defects = [
        {"category": "corrosion", "review_status": "confirmed"},
        {"category": "water_ingress", "review_status": "unreviewed"},
        {"category": "fire_safety", "review_status": "rejected"},
    ]

    counts = insurer_signal_counts(defects)

    assert counts == {"structural": 1, "water": 1, "fire": 0}
