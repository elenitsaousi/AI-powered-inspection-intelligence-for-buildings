from pathlib import Path

from building_risk.db import Database
from building_risk.models import Defect, DocumentClassification, Page
from building_risk.risk import assess_report


def add_report(
    db: Database,
    building_name: str,
    text: str,
    defects: list[Defect],
) -> int:
    report_id = db.create_report(
        f"{building_name}.txt",
        [Page(page_number=1, text=text)],
        DocumentClassification(suitability="inspection_report", reason="test"),
        building_name=building_name,
    )
    db.replace_defects(report_id, defects)
    db.save_assessment(report_id, assess_report(defects))
    return report_id


def defect(category: str, severity: str, quote: str) -> Defect:
    return Defect(
        category=category,
        description=quote,
        location="Roof",
        severity=severity,
        recommended_action="Review and repair.",
        source_page=1,
        source_quote=quote,
    )


def test_portfolio_aggregates_buildings_findings_and_search(tmp_path: Path):
    db = Database(tmp_path / "portfolio.db")
    db.initialize()
    add_report(
        db,
        "Building A",
        "Water infiltration was observed on the roof.",
        [defect("water_ingress", "high", "Water infiltration was observed.")],
    )
    add_report(
        db,
        "Building B",
        "Severe corrosion was identified on steel elements.",
        [defect("corrosion", "high", "Severe corrosion was identified.")],
    )

    overview = db.portfolio_overview()
    ranking = db.portfolio_building_ranking()
    common = db.portfolio_common_defects()
    results = db.portfolio_search_reports("water infiltration")

    assert overview == {
        "reports": 2,
        "buildings": 2,
        "open_findings": 2,
        "urgent_findings": 2,
    }
    assert ranking[0]["risk_score"] >= ranking[1]["risk_score"]
    assert {row["category"] for row in common} == {"water_ingress", "corrosion"}
    assert results[0]["building_name"] == "Building A"


def test_portfolio_excludes_out_of_scope_reports(tmp_path: Path):
    db = Database(tmp_path / "portfolio.db")
    db.initialize()
    db.create_report(
        "proposal.txt",
        [Page(page_number=1, text="Horizon proposal")],
        DocumentClassification(suitability="out_of_scope", reason="test"),
        building_name="Not a building report",
    )

    assert db.portfolio_overview()["reports"] == 0
