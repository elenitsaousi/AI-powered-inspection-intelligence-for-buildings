from __future__ import annotations

import base64
import os
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

from building_risk.ai import (
    answer_question,
    extract_defects,
    get_ai_provider,
    summarize_page,
)
from building_risk.db import Database
from building_risk.models import Defect, Page
from building_risk.pipeline import classify_document, extract_pages
from building_risk.risk import (
    assess_report,
    insurer_signal_counts,
    maintenance_action_queue,
)

load_dotenv()

st.set_page_config(page_title="Building Risk Intelligence", layout="wide")

db = Database(Path(os.getenv("DATABASE_PATH", "data/building_risk.db")))
db.initialize()


def process_report(name: str, content: bytes, media_type: str) -> int:
    pages = extract_pages(name, content)
    classification = classify_document(pages)
    report_id = db.create_report(
        name,
        pages,
        classification,
        original_content=content,
        media_type=media_type,
    )
    defects = (
        extract_defects(pages)
        if classification.suitability != "out_of_scope"
        else []
    )
    db.replace_defects(report_id, defects)
    if classification.suitability != "out_of_scope":
        assessment = assess_report(defects)
        db.save_assessment(report_id, assessment)
    return report_id


def severity_badge(value: str) -> str:
    colors = {
        "low": "#d1fae5",
        "medium": "#fef3c7",
        "high": "#fed7aa",
        "critical": "#fecaca",
    }
    return (
        f"<span style='background:{colors.get(value, '#e5e7eb')};"
        "padding:0.2rem 0.55rem;border-radius:0.5rem;font-weight:600'>"
        f"{value.title()}</span>"
    )


def active_defect_models(report_id: int) -> list[Defect]:
    return [
        Defect.model_validate(dict(defect))
        for defect in db.list_defects(report_id)
        if defect["review_status"] != "rejected"
    ]


st.title("Building Risk Intelligence Assistant")
st.caption(
    "Turn technical assessment reports into a traceable defect register and a "
    "prioritized review queue."
)

with st.sidebar:
    st.header("Reports")
    st.caption(f"AI provider: `{get_ai_provider()}`")
    role = st.radio(
        "View as",
        ["Asset Manager", "Insurer"],
        horizontal=True,
        help="Both roles use the same evidence-backed findings but prioritize different decisions.",
    )
    uploaded = st.file_uploader("Upload a PDF or text report", type=["pdf", "txt"])
    if uploaded and st.button("Process report", type="primary", use_container_width=True):
        with st.spinner("Extracting pages, defects, and risk signals..."):
            try:
                report_id = process_report(
                    uploaded.name, uploaded.getvalue(), uploaded.type or ""
                )
                st.session_state["report_id"] = report_id
                st.success("Report processed")
            except Exception as exc:
                st.error(str(exc))

    reports = db.list_reports()
    if reports:
        options = {f"{row['name']} (#{row['id']})": row["id"] for row in reports}
        labels = list(options)
        current = st.session_state.get("report_id", options[labels[0]])
        default_index = next(
            (index for index, label in enumerate(labels) if options[label] == current), 0
        )
        selected = st.selectbox("Open report", labels, index=default_index)
        st.session_state["report_id"] = options[selected]

report_id = st.session_state.get("report_id")
if not report_id:
    st.info(
        "Upload a report or use `data/sample_condition_report.txt` to explore the demo."
    )
    st.stop()

report = db.get_report(report_id)
if report["suitability"] == "uncertain" and not report["suitability_reason"]:
    stored_pages = db.list_pages(report_id)
    classification = classify_document(
        [
            Page(page_number=row["page_number"], text=row["text"])
            for row in stored_pages
        ]
    )
    db.update_report_classification(report_id, classification)
    report = db.get_report(report_id)
defects = db.list_defects(report_id)
assessment = db.get_assessment(report_id)
active_defects = [defect for defect in defects if defect["review_status"] != "rejected"]

summary_tab, defects_tab, review_tab, ask_tab = st.tabs(
    [
        "Maintenance Summary" if role == "Asset Manager" else "Risk Review",
        "Maintenance Actions" if role == "Asset Manager" else "Risk Findings",
        "Report Review",
        "Ask Report",
    ]
)

with summary_tab:
    st.subheader(report["name"])
    if report["suitability"] == "out_of_scope":
        col1, col2 = st.columns(2)
        col1.metric("Document suitability", "Out of scope")
        col2.metric("Risk assessment", "Not assessed")
        st.warning(report["suitability_reason"])
        st.write(
            "Upload a building inspection report, condition assessment, or defect "
            "report to generate a defect register."
        )
    elif assessment:
        if report["suitability"] == "uncertain":
            st.warning(report["suitability_reason"])
        if role == "Asset Manager":
            action_queue = maintenance_action_queue(defects)
            urgent_count = sum(
                defect["severity"] in {"high", "critical"} for defect in action_queue
            )
            col1, col2, col3 = st.columns(3)
            col1.metric("Maintenance priority", assessment["priority"].title())
            col2.metric("Urgent actions", urgent_count)
            col3.metric("Open findings", len(action_queue))
            st.write(
                "Use this queue to prioritize inspection follow-up and maintenance "
                "planning from the findings in this report."
            )
            st.markdown("**Recommended maintenance order**")
            if action_queue:
                for index, defect in enumerate(action_queue[:5], start=1):
                    st.write(
                        f"{index}. {defect['recommended_action']} "
                        f"({defect['location']}, {defect['severity']} severity)"
                    )
            else:
                st.write("- No open maintenance actions were extracted.")
            st.warning(
                "Priorities are based on report wording and require technical review "
                "before budget or intervention decisions."
            )
        else:
            signals = insurer_signal_counts(defects)
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Risk review score", f"{assessment['score']}/100")
            col2.metric("Review priority", assessment["priority"].title())
            col3.metric("Structural signals", signals["structural"])
            col4.metric("Water / fire signals", signals["water"] + signals["fire"])
            st.write(assessment["summary"])
            st.markdown("**Main risk drivers**")
            for reason in assessment["reasons"]:
                st.write(f"- {reason}")
            st.warning(
                "This is a report-based review priority, not a prediction of loss "
                "probability, an underwriting decision, or a safety determination."
            )

with defects_tab:
    if report["suitability"] == "out_of_scope":
        st.info("Defect extraction was skipped because this document is out of scope.")
    elif not defects:
        st.info("No defects were extracted from this report.")
    rejected_defects = [
        defect for defect in defects if defect["review_status"] == "rejected"
    ]
    displayed_defects = (
        maintenance_action_queue(defects) + rejected_defects
        if role == "Asset Manager"
        else active_defects + rejected_defects
    )
    for defect in displayed_defects:
        with st.expander(
            f"{defect['category'].replace('_', ' ').title()} · "
            f"{defect['location']} · {defect['severity'].title()}"
        ):
            left, right = st.columns([2, 1])
            with left:
                st.write(defect["description"])
                st.markdown(f"**Recommended action:** {defect['recommended_action']}")
                st.markdown(
                    f"**Evidence (page {defect['source_page']}):** "
                    f"> {defect['source_quote']}"
                )
            with right:
                st.markdown(severity_badge(defect["severity"]), unsafe_allow_html=True)
                st.write(f"Confidence: {defect['confidence']:.0%}")
                if defect["review_status"] == "rejected":
                    st.caption("Excluded from role-specific KPIs")
                status = st.selectbox(
                    "Review status",
                    ["unreviewed", "confirmed", "rejected"],
                    index=["unreviewed", "confirmed", "rejected"].index(
                        defect["review_status"]
                    ),
                    key=f"status-{defect['id']}",
                )
                if status != defect["review_status"]:
                    db.update_review_status(defect["id"], status)
                    db.save_assessment(
                        report_id, assess_report(active_defect_models(report_id))
                    )
                    st.rerun()

with review_tab:
    pages = db.list_pages(report_id)
    page_number = st.selectbox("Page", [page["page_number"] for page in pages])
    page = next(page for page in pages if page["page_number"] == page_number)
    left, right = st.columns([1, 1.35], gap="large")
    with left:
        st.subheader(f"Page {page_number} summary")
        page_summary = page["summary"]
        if not page_summary:
            with st.spinner("Summarizing selected page..."):
                page_summary = summarize_page(
                    Page(page_number=page["page_number"], text=page["text"])
                )
                db.save_page_summary(page["id"], page_summary)
        st.markdown(page_summary)
        with st.expander("Extracted text"):
            st.text_area(
                "Page text",
                page["text"],
                height=360,
                disabled=True,
                label_visibility="collapsed",
            )

    with right:
        st.subheader("Original document")
        original_content = report["original_content"]
        if not original_content:
            st.info(
                "The original file was not stored for this older report. Re-upload it "
                "to enable the synchronized document preview."
            )
        elif report["media_type"] == "application/pdf" or report["name"].lower().endswith(
            ".pdf"
        ):
            encoded_pdf = base64.b64encode(original_content).decode("ascii")
            components.html(
                (
                    "<iframe "
                    f'src="data:application/pdf;base64,{encoded_pdf}'
                    f'#page={page_number}&view=FitH" '
                    'width="100%" height="680" style="border:1px solid #444;'
                    'border-radius:8px;"></iframe>'
                ),
                height=700,
            )
        else:
            st.text_area(
                "Original text file",
                original_content.decode("utf-8", errors="replace"),
                height=650,
                disabled=True,
                label_visibility="collapsed",
            )

with ask_tab:
    question = st.text_input(
        "Ask a question",
        placeholder=(
            "Which maintenance actions should be prioritized?"
            if role == "Asset Manager"
            else "What are the main report-based risk drivers?"
        ),
    )
    if question:
        with st.spinner("Searching report evidence..."):
            answer = answer_question(question, report_id, db, perspective=role)
        st.write(answer.text)
        if answer.citations:
            st.markdown("**Sources**")
            for citation in answer.citations:
                st.write(f"- Page {citation.page}: {citation.quote}")
