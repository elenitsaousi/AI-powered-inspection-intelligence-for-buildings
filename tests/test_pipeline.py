from building_risk.pipeline import classify_document, clean_text, extract_pages


def test_clean_text_normalizes_spacing():
    assert clean_text("A   defect\n\n\nwas found") == "A defect\n\nwas found"


def test_extract_text_pages():
    content = b"First page\n--- PAGE 2 ---\nSecond page"
    pages = extract_pages("report.txt", content)

    assert [page.page_number for page in pages] == [1, 2]
    assert pages[1].text == "Second page"


def test_classify_inspection_report():
    pages = extract_pages(
        "report.txt",
        b"Building condition assessment report. Water infiltration was observed.",
    )

    classification = classify_document(pages)

    assert classification.suitability == "inspection_report"


def test_classify_facility_condition_assessment():
    pages = extract_pages(
        "report.txt",
        b"Facility Condition Assessment prepared for a public building.",
    )

    assert classify_document(pages).suitability == "inspection_report"


def test_classify_grant_proposal_as_out_of_scope():
    pages = extract_pages(
        "proposal.txt",
        (
            b"HORIZON-MSCA proposal number 123. Type of Action and Model Grant "
            b"Agreement. Participants, budget, ethics and security."
        ),
    )

    classification = classify_document(pages)

    assert classification.suitability == "out_of_scope"
    assert "grant or research funding proposal" in classification.reason
    assert "proposal number" in classification.reason


def test_classify_unknown_document_for_review_instead_of_rejecting():
    pages = extract_pages(
        "technical-note.txt",
        b"Technical observations and measurements recorded during a site visit.",
    )

    classification = classify_document(pages)

    assert classification.suitability == "inspection_report"
    assert "processed for human review" in classification.reason


def test_classify_services_contract_as_out_of_scope():
    pages = extract_pages(
        "contract.txt",
        (
            "ΤΡΟΠΟΠΟΙΗΣΗ ΣΥΜΒΑΣΗΣ ΑΝΑΘΕΣΗΣ ΕΡΓΟΥ. "
            "Η αμοιβή εξωτερικού συνεργάτη τροποποιείται. ΟΙ ΣΥΜΒΑΛΛΟΜΕΝΟΙ."
        ).encode(),
    )

    classification = classify_document(pages)

    assert classification.suitability == "out_of_scope"
    assert "employment or services contract" in classification.reason
