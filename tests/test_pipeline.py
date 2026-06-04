from building_risk.pipeline import clean_text, extract_pages


def test_clean_text_normalizes_spacing():
    assert clean_text("A   defect\n\n\nwas found") == "A defect\n\nwas found"


def test_extract_text_pages():
    content = b"First page\n--- PAGE 2 ---\nSecond page"
    pages = extract_pages("report.txt", content)

    assert [page.page_number for page in pages] == [1, 2]
    assert pages[1].text == "Second page"

