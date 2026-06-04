from __future__ import annotations

import base64
import html
import os
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

from building_risk.ai import extract_defects, get_ai_provider, summarize_page
from building_risk.db import Database
from building_risk.models import Defect, Page
from building_risk.pipeline import classify_document, extract_pages
from building_risk.risk import assess_report, maintenance_action_queue

load_dotenv()

st.set_page_config(page_title="InspectIQ", page_icon="🏢", layout="wide")

db = Database(Path(os.getenv("DATABASE_PATH", "data/building_risk.db")))
db.initialize()


def apply_styles() -> None:
    st.markdown(
        """
        <style>
        :root {
            color-scheme: light;
        }
        [data-testid="stAppViewContainer"],
        [data-testid="stMain"],
        .stApp {
            background: #f7f9fc;
            color: #172033;
        }
        [data-testid="stHeader"] {
            background: #f7f9fc;
        }
        [data-testid="stMain"] p,
        [data-testid="stMain"] li,
        [data-testid="stMain"] label,
        [data-testid="stMain"] span,
        [data-testid="stMain"] div {
            color: #172033;
        }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #071a33 0%, #0b2445 100%);
        }
        [data-testid="stSidebar"] *,
        [data-testid="stSidebar"] p,
        [data-testid="stSidebar"] span,
        [data-testid="stSidebar"] label,
        [data-testid="stSidebar"] div {
            color: #f7fbff;
        }
        [data-testid="stSidebar"] [role="radiogroup"] label {
            padding: 0.55rem 0.75rem;
            border-radius: 0.45rem;
            margin-bottom: 0.2rem;
        }
        [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
            background: #1559b7;
        }
        [data-testid="stMetric"] {
            border: 1px solid #d7e0eb;
            border-radius: 0.65rem;
            padding: 1rem;
            background: #ffffff;
            box-shadow: 0 2px 6px rgba(10, 35, 70, 0.06);
        }
        [data-testid="stMetric"] * {
            color: #172033 !important;
        }
        [data-testid="stMetricLabel"] {
            color: #52627a !important;
        }
        [data-testid="stMetricValue"] {
            color: #0b1f3a !important;
            font-weight: 700;
        }
        [data-testid="stFileUploaderDropzone"],
        [data-baseweb="select"] > div,
        [data-baseweb="input"] > div,
        [data-baseweb="textarea"] > div {
            background: #ffffff !important;
            border-color: #cbd7e6 !important;
        }
        [data-testid="stFileUploaderDropzone"] *,
        [data-baseweb="select"] *,
        [data-baseweb="input"] *,
        [data-baseweb="textarea"] * {
            color: #172033 !important;
        }
        [data-testid="stTabs"] button {
            color: #52627a !important;
        }
        [data-testid="stTabs"] button[aria-selected="true"] {
            color: #1559b7 !important;
        }
        [data-testid="stAlert"] {
            color: #172033;
        }
        .block-container { padding-top: 2rem; max-width: 1500px; }
        h1, h2, h3 { color: #0b1f3a !important; }
        .page-caption {
            color: #52627a !important;
            margin-top: -0.8rem;
            margin-bottom: 1.5rem;
        }
        .brand-title { font-size: 1.25rem; font-weight: 700; margin-bottom: 0; }
        .brand-subtitle { font-size: 0.72rem; color: #b8c7dc !important; }
        .asset-manager-card {
            margin-top: 2rem; padding: 0.8rem; border-top: 1px solid #29415f;
            font-size: 0.85rem;
        }
        .dashboard-table {
            width: 100%; border-collapse: collapse; background: #fff;
            border: 1px solid #e3eaf3; border-radius: 0.6rem; overflow: hidden;
        }
        .dashboard-table th {
            text-align: left; padding: 0.75rem; color: #64748b; font-size: 0.78rem;
            border-bottom: 1px solid #e3eaf3; background: #f8fafc;
        }
        .dashboard-table td {
            padding: 0.75rem; color: #1e293b; font-size: 0.85rem;
            border-bottom: 1px solid #edf2f7;
        }
        .bar-row { margin-bottom: 0.8rem; }
        .bar-label { font-size: 0.82rem; color: #334155; margin-bottom: 0.2rem; }
        .bar-track { height: 0.55rem; background: #edf2f7; border-radius: 1rem; }
        .bar-fill { height: 0.55rem; background: #2463c7; border-radius: 1rem; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def process_report(name: str, content: bytes, media_type: str, building_name: str = "") -> int:
    pages = extract_pages(name, content)
    classification = classify_document(pages)
    report_id = db.create_report(
        name,
        pages,
        classification,
        original_content=content,
        media_type=media_type,
        building_name=building_name,
    )
    defects = extract_defects(pages) if classification.suitability != "out_of_scope" else []
    db.replace_defects(report_id, defects)
    if classification.suitability != "out_of_scope":
        db.save_assessment(report_id, assess_report(defects))
    return report_id


def active_defect_models(report_id: int) -> list[Defect]:
    return [
        Defect.model_validate(dict(defect))
        for defect in db.list_defects(report_id)
        if defect["review_status"] != "rejected"
    ]


def report_options() -> dict[str, int]:
    return {
        f"{row['building_name']} · {row['name']}": row["id"]
        for row in db.list_reports()
    }


def select_report(label: str, key: str) -> int | None:
    options = report_options()
    if not options:
        st.info("No reports are available yet. Upload a building inspection report first.")
        return None
    labels = list(options)
    current_id = st.session_state.get("report_id")
    default_index = next(
        (index for index, item in enumerate(labels) if options[item] == current_id), 0
    )
    selected = st.selectbox(label, labels, index=default_index, key=key)
    report_id = options[selected]
    st.session_state["report_id"] = report_id
    return report_id


def priority_name(score: int) -> str:
    if score >= 75:
        return "Critical"
    if score >= 45:
        return "High"
    if score >= 20:
        return "Medium"
    return "Low"


def format_currency(value: float | int) -> str:
    return f"${value:,.0f}"


def render_table(rows: list[dict], columns: dict[str, str]) -> None:
    if not rows:
        st.info("No data is available yet.")
        return
    headers = "".join(f"<th>{html.escape(label)}</th>" for label in columns.values())
    body = ""
    for row in rows:
        cells = "".join(
            f"<td>{html.escape(str(row.get(key, '')))}</td>" for key in columns
        )
        body += f"<tr>{cells}</tr>"
    st.markdown(
        f'<table class="dashboard-table"><thead><tr>{headers}</tr></thead>'
        f"<tbody>{body}</tbody></table>",
        unsafe_allow_html=True,
    )


def render_defect_bars(common: list[dict]) -> None:
    maximum = max(row["findings"] for row in common)
    blocks = []
    for row in common:
        label = row["category"].replace("_", " ").title()
        width = round(row["findings"] / maximum * 100)
        blocks.append(
            '<div class="bar-row">'
            f'<div class="bar-label">{html.escape(label)} · {row["findings"]} findings</div>'
            '<div class="bar-track">'
            f'<div class="bar-fill" style="width:{width}%"></div>'
            "</div></div>"
        )
    st.markdown("".join(blocks), unsafe_allow_html=True)


def render_overview() -> None:
    overview = db.portfolio_overview()
    ranking = [dict(row) for row in db.portfolio_building_ranking()]
    common = [dict(row) for row in db.portfolio_common_defects()]
    average_score = (
        round(sum(row["risk_score"] for row in ranking) / len(ranking)) if ranking else 0
    )
    critical_issues = sum(row["urgent_findings"] for row in ranking)

    st.title("Portfolio Overview")
    st.markdown(
        '<div class="page-caption">Real-time overview of your building portfolio health</div>',
        unsafe_allow_html=True,
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Buildings", overview["buildings"])
    col2.metric("Total Reports", overview["reports"])
    col3.metric("Critical Issues", critical_issues)
    col4.metric("Average Risk Score", f"{average_score}/100")

    left, right = st.columns([1.7, 1], gap="large")
    with left:
        st.subheader("Building Risk Overview")
        if ranking:
            table = [
                {
                    "Building": row["building_name"],
                    "Risk Score": row["risk_score"],
                    "Risk Level": priority_name(row["risk_score"]),
                    "Open Findings": row["open_findings"],
                    "Urgent Issues": row["urgent_findings"],
                }
                for row in ranking
            ]
            render_table(
                table,
                {
                    "Building": "Building",
                    "Risk Score": "Risk Score",
                    "Risk Level": "Risk Level",
                    "Open Findings": "Open Findings",
                    "Urgent Issues": "Urgent Issues",
                },
            )
        else:
            st.info("No in-scope reports have been processed yet.")

    with right:
        st.subheader("Most Common Findings")
        if common:
            render_defect_bars(common)
            render_table(
                [
                    {
                        "Finding": row["category"].replace("_", " ").title(),
                        "Findings": row["findings"],
                        "Buildings": row["buildings"],
                    }
                    for row in common
                ],
                {"Finding": "Finding", "Findings": "Findings", "Buildings": "Buildings"},
            )
        else:
            st.info("No structured findings are available yet.")


def render_buildings() -> None:
    ranking = [dict(row) for row in db.portfolio_building_ranking()]
    st.title("Buildings")
    st.markdown(
        '<div class="page-caption">Compare maintenance priorities across the portfolio</div>',
        unsafe_allow_html=True,
    )
    if not ranking:
        st.info("No buildings are available yet.")
        return

    render_table(
        [
            {
                "Building": row["building_name"],
                "Risk Score": row["risk_score"],
                "Risk Level": priority_name(row["risk_score"]),
                "Reports": row["reports"],
                "Open Findings": row["open_findings"],
                "Urgent Actions": row["urgent_findings"],
            }
            for row in ranking
        ],
        {
            "Building": "Building",
            "Risk Score": "Risk Score",
            "Risk Level": "Risk Level",
            "Reports": "Reports",
            "Open Findings": "Open Findings",
            "Urgent Actions": "Urgent Actions",
        },
    )

    building = st.selectbox("Open building", [row["building_name"] for row in ranking])
    reports = [row for row in db.list_reports() if row["building_name"] == building]
    st.subheader(f"{building} reports")
    render_table(
        [
            {
                "Report ID": row["id"],
                "Report": row["name"],
                "Suitability": row["suitability"].replace("_", " ").title(),
                "Uploaded": row["created_at"],
            }
            for row in reports
        ],
        {
            "Report ID": "Report ID",
            "Report": "Report",
            "Suitability": "Suitability",
            "Uploaded": "Uploaded",
        },
    )


def render_report_review(report_id: int, report: dict) -> None:
    pages = db.list_pages(report_id)
    page_number = st.selectbox("Page", [page["page_number"] for page in pages], key="review_page")
    page = next(page for page in pages if page["page_number"] == page_number)
    left, right = st.columns([1, 1.35], gap="large")
    with left:
        st.subheader(f"Page {page_number} Summary")
        page_summary = page["summary"]
        if not page_summary:
            with st.spinner("Summarizing selected page..."):
                page_summary = summarize_page(Page(page_number=page_number, text=page["text"]))
                db.save_page_summary(page["id"], page_summary)
        st.markdown(page_summary)
    with right:
        st.subheader("Original Document")
        original_content = report["original_content"]
        if not original_content:
            st.info("Re-upload this older report to enable the synchronized preview.")
        elif report["media_type"] == "application/pdf" or report["name"].lower().endswith(".pdf"):
            encoded_pdf = base64.b64encode(original_content).decode("ascii")
            components.html(
                (
                    "<iframe "
                    f'src="data:application/pdf;base64,{encoded_pdf}#page={page_number}&view=FitH" '
                    'width="100%" height="680" style="border:1px solid #d8e1ec;'
                    'border-radius:8px;"></iframe>'
                ),
                height=700,
            )
        else:
            st.text_area(
                "Original text",
                original_content.decode("utf-8", errors="replace"),
                height=650,
                disabled=True,
                label_visibility="collapsed",
            )


def render_report_analysis(report_id: int) -> None:
    report = dict(db.get_report(report_id))
    defects = db.list_defects(report_id)
    assessment = db.get_assessment(report_id)
    action_queue = maintenance_action_queue(defects)
    immediate_cost = sum(
        defect["estimated_cost"] or 0
        for defect in action_queue
        if defect["cost_type"] == "immediate"
    )

    st.title("Report Analysis")
    st.markdown(
        f'<div class="page-caption">{report["building_name"]} · {report["name"]}</div>',
        unsafe_allow_html=True,
    )

    if report["suitability"] == "out_of_scope":
        st.warning(report["suitability_reason"])
        return

    summary_tab, defects_tab, review_tab, raw_tab = st.tabs(
        ["Executive Summary", "Detected Findings", "Report Review", "Raw Text"]
    )
    with summary_tab:
        if assessment:
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Overall Risk Score", f"{assessment['score']}/100")
            col2.metric("Maintenance Priority", assessment["priority"].title())
            col3.metric("Detected Findings", len(action_queue))
            col4.metric(
                "Immediate Repair Cost",
                format_currency(immediate_cost) if immediate_cost else "Not stated",
            )
            st.write(assessment["summary"])
            st.subheader("Recommended Maintenance Order")
            for index, defect in enumerate(action_queue[:6], start=1):
                st.write(
                    f"{index}. {defect['recommended_action']} "
                    f"({defect['location']}, {defect['severity']} severity)"
                )
            st.warning(
                "Priorities are based on report wording and require technical review "
                "before budget or intervention decisions."
            )

    with defects_tab:
        if not defects:
            st.info("No actionable findings were extracted from this report.")
        for defect in action_queue + [
            item for item in defects if item["review_status"] == "rejected"
        ]:
            with st.expander(
                f"{defect['category'].replace('_', ' ').title()} · "
                f"{defect['location']} · {defect['severity'].title()}"
            ):
                st.write(defect["description"])
                st.markdown(f"**Recommended action:** {defect['recommended_action']}")
                if defect["estimated_cost"] is not None:
                    st.markdown(
                        f"**Estimated cost:** {format_currency(defect['estimated_cost'])} "
                        f"({defect['cost_type'].replace('_', ' ')})"
                    )
                st.markdown(
                    f"**Evidence (page {defect['source_page']}):** "
                    f"> {defect['source_quote']}"
                )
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
                    db.save_assessment(report_id, assess_report(active_defect_models(report_id)))
                    st.rerun()

    with review_tab:
        render_report_review(report_id, report)

    with raw_tab:
        pages = db.list_pages(report_id)
        page_number = st.selectbox(
            "Page", [page["page_number"] for page in pages], key="raw_page"
        )
        page = next(page for page in pages if page["page_number"] == page_number)
        st.text_area("Extracted page text", page["text"], height=600, disabled=True)


def render_reports() -> None:
    st.title("Reports")
    st.markdown(
        '<div class="page-caption">Open a processed report and review its structured findings</div>',
        unsafe_allow_html=True,
    )
    report_id = select_report("Select report", "reports_select")
    if report_id:
        render_report_analysis(report_id)


def render_upload_reports() -> None:
    st.title("Upload Reports")
    st.markdown(
        '<div class="page-caption">Upload inspection reports and documents for analysis</div>',
        unsafe_allow_html=True,
    )
    left, right = st.columns([1.5, 1], gap="large")
    with left:
        uploaded_files = st.file_uploader(
            "Drag and drop PDF or text reports",
            type=["pdf", "txt"],
            accept_multiple_files=True,
        )
        if uploaded_files:
            st.caption(
                "Building names default to filenames. Upload reports individually when "
                "you need to provide a custom building name."
            )
        custom_building = ""
        if uploaded_files and len(uploaded_files) == 1:
            custom_building = st.text_input(
                "Building name",
                placeholder=Path(uploaded_files[0].name).stem,
            )
        if uploaded_files and st.button("Process Reports", type="primary"):
            progress = st.progress(0)
            for index, uploaded in enumerate(uploaded_files, start=1):
                with st.spinner(f"Processing {uploaded.name}..."):
                    report_id = process_report(
                        uploaded.name,
                        uploaded.getvalue(),
                        uploaded.type or "",
                        building_name=custom_building.strip(),
                    )
                    st.session_state["report_id"] = report_id
                progress.progress(index / len(uploaded_files))
            st.success(f"Processed {len(uploaded_files)} report(s).")

    with right:
        st.subheader("Recent Uploads")
        reports = db.list_reports()[:8]
        if reports:
            render_table(
                [
                    {
                        "Building": row["building_name"],
                        "Report": row["name"],
                        "Status": (
                            "Out of scope"
                            if row["suitability"] == "out_of_scope"
                            else "Processed"
                        ),
                    }
                    for row in reports
                ],
                {"Building": "Building", "Report": "Report", "Status": "Status"},
            )
        else:
            st.info("No reports uploaded yet.")


def portfolio_answer(question: str) -> str:
    normalized = question.lower()
    ranking = [dict(row) for row in db.portfolio_building_ranking()]
    common = [dict(row) for row in db.portfolio_common_defects()]

    if "common" in normalized and "defect" in normalized:
        if not common:
            return "No structured defects are available yet."
        return "\n".join(
            f"- **{row['category'].replace('_', ' ').title()}**: "
            f"{row['findings']} finding(s) across {row['buildings']} building(s)"
            for row in common[:8]
        )
    if ("urgent" in normalized or "highest" in normalized) and ranking:
        urgent = [row for row in ranking if row["urgent_findings"] > 0] or ranking
        return "\n".join(
            f"{index}. **{row['building_name']}**: score {row['risk_score']}/100, "
            f"{row['urgent_findings']} urgent action(s)"
            for index, row in enumerate(urgent[:8], start=1)
        )

    search_query = question
    if "mentioning" in normalized:
        search_query = normalized.split("mentioning", 1)[1].strip(" .?")
    results = [dict(row) for row in db.portfolio_search_reports(search_query)]
    if results:
        return "\n".join(
            f"- **{row['building_name']}** · {row['name']} (report #{row['id']})"
            for row in results
        )
    return (
        "I could not find matching evidence in the in-scope report portfolio. "
        "Try a defect term such as water infiltration, corrosion, crack, or fire."
    )


def render_ai_assistant() -> None:
    st.title("AI Assistant")
    st.markdown(
        '<div class="page-caption">Ask questions about your building portfolio</div>',
        unsafe_allow_html=True,
    )
    suggestions = [
        "Which buildings require urgent maintenance?",
        "What are the most common defects across the portfolio?",
        "Show all reports mentioning water infiltration.",
        "Which buildings have the highest risk score?",
    ]
    left, right = st.columns([1, 2], gap="large")
    with left:
        st.subheader("Suggested Questions")
        selected = st.radio(
            "Suggested questions",
            suggestions,
            label_visibility="collapsed",
        )
    with right:
        question = st.text_input(
            "Ask anything about your reports, defects, or buildings",
            value=selected,
        )
        if question:
            st.markdown(portfolio_answer(question))
            st.caption(
                "Answers are generated from structured findings and full-text report "
                "search. They require human review."
            )


apply_styles()

with st.sidebar:
    st.markdown('<p class="brand-title">⬡ InspectIQ</p>', unsafe_allow_html=True)
    st.markdown(
        '<p class="brand-subtitle">Building Intelligence</p>',
        unsafe_allow_html=True,
    )
    st.caption(f"AI provider: {get_ai_provider()}")
    page = st.radio(
        "Navigation",
        ["Overview", "Buildings", "Reports", "Upload Reports", "AI Assistant"],
        label_visibility="collapsed",
    )
    st.markdown(
        '<div class="asset-manager-card"><strong>Asset Manager</strong><br>'
        '<span style="color:#b8c7dc">Portfolio Administrator</span></div>',
        unsafe_allow_html=True,
    )

if page == "Overview":
    render_overview()
elif page == "Buildings":
    render_buildings()
elif page == "Reports":
    render_reports()
elif page == "Upload Reports":
    render_upload_reports()
else:
    render_ai_assistant()
