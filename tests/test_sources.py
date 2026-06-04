from pathlib import Path

from building_risk.sources import load_sources, safe_filename


def test_public_source_manifest_has_direct_reports():
    sources = load_sources(Path("data/public_report_sources.csv"))

    assert len(sources) >= 10
    assert sum(bool(source["download_url"]) for source in sources) >= 8
    assert all(source["source_page"].startswith("https://") for source in sources)


def test_safe_filename():
    assert safe_filename("Exeter Town Hall") == "exeter-town-hall.pdf"
