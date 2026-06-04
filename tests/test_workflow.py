from pathlib import Path

from building_risk.ai import extract_defects
from building_risk.db import Database
from building_risk.pipeline import classify_document, extract_pages
from building_risk.risk import assess_report


def test_report_to_defect_register(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("AI_PROVIDER", "rules")
    text = (
        "Significant water infiltration was observed at the roof membrane. "
        "Urgent repair is recommended."
    )
    pages = extract_pages("report.txt", text.encode())
    classification = classify_document(pages)
    defects = extract_defects(pages)
    db = Database(tmp_path / "test.db")
    db.initialize()
    report_id = db.create_report("report.txt", pages, classification)
    db.replace_defects(report_id, defects)
    db.save_assessment(report_id, assess_report(defects))

    stored = db.list_defects(report_id)
    assessment = db.get_assessment(report_id)

    assert len(stored) == 1
    assert stored[0]["category"] == "water_ingress"
    assert stored[0]["source_page"] == 1
    assert assessment["score"] > 0
    assert db.get_report(report_id)["suitability"] == "inspection_report"
