from building_risk.models import Defect
from building_risk.risk import assess_report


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
