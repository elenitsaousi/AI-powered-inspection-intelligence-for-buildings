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
    content = text.encode()
    report_id = db.create_report(
        "report.txt",
        pages,
        classification,
        original_content=content,
        media_type="text/plain",
    )
    db.replace_defects(report_id, defects)
    db.save_assessment(report_id, assess_report(defects))

    stored = db.list_defects(report_id)
    assessment = db.get_assessment(report_id)

    assert len(stored) == 1
    assert stored[0]["category"] == "water_ingress"
    assert stored[0]["source_page"] == 1
    assert assessment["score"] > 0
    report = db.get_report(report_id)
    assert report["suitability"] == "inspection_report"
    assert report["original_content"] == content
    assert report["media_type"] == "text/plain"

    replacement = b"Replacement original content"
    db.update_report_original_file(report_id, replacement, "text/plain")
    assert db.get_report(report_id)["original_content"] == replacement

    page = db.list_pages(report_id)[0]
    db.save_page_summary(page["id"], "Cached summary")
    assert db.list_pages(report_id)[0]["summary"] == "Cached summary"
