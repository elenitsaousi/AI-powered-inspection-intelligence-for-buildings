from __future__ import annotations

from building_risk.models import Defect, RiskAssessment

CATEGORY_WEIGHTS = {
    "structural_crack": 28,
    "corrosion": 18,
    "water_ingress": 14,
    "concrete_spalling": 20,
    "fire_safety": 30,
    "other": 8,
}

SEVERITY_MULTIPLIERS = {
    "low": 0.5,
    "medium": 1.0,
    "high": 1.5,
    "critical": 2.0,
}

SEVERITY_ORDER = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

INSURER_SIGNAL_CATEGORIES = {
    "structural": {"structural_crack", "corrosion", "concrete_spalling"},
    "water": {"water_ingress"},
    "fire": {"fire_safety"},
}


def assess_report(defects: list[Defect]) -> RiskAssessment:
    if not defects:
        return RiskAssessment(
            score=0,
            priority="low",
            summary="No defect signals were extracted. The report still requires human review.",
            reasons=["No structured defects were identified."],
        )

    contributions = []
    for defect in defects:
        base = CATEGORY_WEIGHTS.get(defect.category, CATEGORY_WEIGHTS["other"])
        contribution = round(base * SEVERITY_MULTIPLIERS[defect.severity])
        contributions.append((contribution, defect))

    score = min(100, sum(value for value, _ in contributions))
    priority = (
        "critical"
        if score >= 75
        else "high"
        if score >= 45
        else "medium"
        if score >= 20
        else "low"
    )
    top = sorted(contributions, key=lambda item: item[0], reverse=True)[:3]
    reasons = [
        f"{defect.category.replace('_', ' ').title()} at {defect.location} "
        f"contributes {value} points ({defect.severity} severity)."
        for value, defect in top
    ]
    summary = (
        f"The report contains {len(defects)} extracted defect signal(s) and has been "
        f"assigned a {priority} review priority. The highest-contributing issues are "
        + ", ".join(defect.category.replace("_", " ") for _, defect in top)
        + "."
    )
    return RiskAssessment(
        score=score, priority=priority, summary=summary, reasons=reasons
    )


def maintenance_action_queue(defects: list[dict]) -> list[dict]:
    active = [defect for defect in defects if defect["review_status"] != "rejected"]
    return sorted(
        active,
        key=lambda defect: (
            SEVERITY_ORDER.get(defect["severity"], 0),
            defect["confidence"],
        ),
        reverse=True,
    )


def insurer_signal_counts(defects: list[dict]) -> dict[str, int]:
    active = [defect for defect in defects if defect["review_status"] != "rejected"]
    return {
        name: sum(defect["category"] in categories for defect in active)
        for name, categories in INSURER_SIGNAL_CATEGORIES.items()
    }
