# Building Risk Intelligence Assistant

A small building intelligence product that turns technical assessment reports into
structured defects, searchable evidence, and portfolio-level decision support.

## Problem and User

The primary user is an **asset manager** who receives inspection reports, defect
reports, technical assessments, and maintenance observations across a building
portfolio. They need to prioritize maintenance actions, urgent findings, and budget
discussions without losing the evidence required for a technical decision.

Building inspectors remain an important supporting user because they produce and
validate the underlying technical findings.

The Asset Manager dashboard reuses one evidence-backed defect register to order
maintenance actions, compare buildings, surface common defect categories, rank
report-based review priority, and search all in-scope reports. Recurring defects and
cost trends still require report history and normalized cost data.

The product extracts explicit condition findings, links every finding to its source page and
quote, applies a transparent priority score, and supports evidence-backed questions.
It does **not** make compliance or safety determinations.

This is relevant to SECO because inspection reports, technical assessments, and
defect observations are valuable but mostly unstructured. A reviewable structured
layer makes that information easier to search, compare, and reuse.

## Product Scope

- Navigate an Asset Manager dashboard with Overview, Buildings, Reports, Upload
  Reports, and AI Assistant workspaces.
- Upload PDF or UTF-8 text reports.
- Assign a building identity so multiple reports become a comparable portfolio.
- Process documents for review unless strong evidence identifies an unrelated domain,
  then explain why the document was excluded.
- Extract and clean page text.
- Extract condition category, location, severity, action, page, quote, confidence,
  and explicitly stated repair cost.
- Store reports, pages, defects, review status, and risk assessments in SQLite.
- Search report text with SQLite FTS5 and answer questions with citations.
- Review a selected page with a cached AI summary beside the original uploaded file.
- Compare buildings, common defect categories, urgent findings, and risk review scores.
- Search all in-scope reports for conditions such as water infiltration.
- Confirm or reject extracted defects in the UI.
- Explain the rule-based review priority score.

## Architecture

```text
PDF / text report
      |
      v
page extraction and cleaning
      |
      +------> document suitability classification
      |                  |
      |                  +------> skip defect extraction for out-of-scope documents
      |
      +------> SQLite report_pages + FTS5 retrieval
      |
      v
local Ollama structured extraction / optional OpenAI / deterministic fallback
      |
      v
SQLite defect register --> transparent risk rules --> Streamlit review UI
                         |
                         +------> portfolio aggregations and cross-report search
```

SQLite is the source of truth. FTS5 replaces a vector database for this MVP because
the data volume is small, lexical retrieval is inspectable, and it avoids an
additional service. A production system should evaluate hybrid lexical and embedding
retrieval before choosing a search architecture.

## Run Locally

Install [Ollama](https://ollama.com/) and download the default local model:

```bash
ollama pull qwen2.5:7b-instruct
```

Then run the application:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
streamlit run app.py
```

Upload `data/sample_condition_report.txt` for a quick single-report demo. Use
`data/public_report_sources.csv` as a reproducible evaluation corpus for portfolio
testing.

Download a small subset of the direct public reports:

```bash
python -m building_risk.sources --limit 3
```

The PDFs are written to `data/public_reports/`, which is ignored by Git. Upload them
through the app and use the report filename as the initial building identity.

## Demo Flow

1. Start the app and upload `data/sample_condition_report.txt`.
2. Open **Reports** and review the extracted findings, source quotes, and
   maintenance priority.
3. Open **Report Review** and select a page to see the AI-assisted page summary next
   to the original uploaded document.
4. Upload one or more public FCA/PCA reports from the manifest and compare buildings
   in **Overview** and **Buildings**.
5. Ask the **AI Assistant**: "Which buildings require urgent maintenance?" or
   "Show all reports mentioning water infiltration."
6. Upload an unrelated document to see the out-of-scope explanation before any risk
   score is assigned.

For a 2-3 minute video, show one relevant report, one portfolio view, one assistant
answer, and one rejected out-of-scope document. The intended message is:
`Report -> structured findings -> evidence -> portfolio prioritization`.

The default `AI_PROVIDER=ollama` processes report text locally through Ollama's
`/api/chat` endpoint. Ollama receives a Pydantic JSON Schema for finding extraction,
and its response is validated before storage. Configure the local endpoint and model
with `OLLAMA_BASE_URL` and `OLLAMA_MODEL`. See the official
[Ollama Structured Outputs documentation](https://docs.ollama.com/capabilities/structured-outputs)
and the [qwen2.5:7b-instruct model page](https://ollama.com/library/qwen2.5%3A7b-instruct).

The provider is explicit to prevent accidental cloud processing or cost:

```env
AI_PROVIDER=ollama  # local model, default
AI_PROVIDER=openai  # requires OPENAI_API_KEY and API billing
AI_PROVIDER=rules   # no LLM; limited deterministic demo mode
```

If the selected LLM is unavailable or returns an invalid response, the app falls
back to the deterministic extractor so the review workflow remains usable. The
extractor prioritizes summary, recommendation, deferred-maintenance, and cost-table
pages instead of assuming every PCA, FCA, or inspection report has the same layout.

## Data Sources

The committed sample is synthetic so the repository remains small and safe. It is
designed to resemble common condition assessment observations, but it is not an
engineering report.

The repository also includes `data/public_report_sources.csv`, a reproducible manifest
of public building-level reports and report collections. It records the public source
page separately from direct PDF download URLs so the collection step is auditable.
The strongest sources are:

- [Town of Exeter Facility Conditions Assessment Reports 2023](https://www.exeternh.gov/publicworks/facility-conditions-assessment-reports-2023)
- [Richmond Public Schools Facilities Condition Assessments](https://www.rvaschools.net/operating-office/facility-services/school-design-updates/facilities-conditions-assessments)
- [Texas Department of Housing and Community Affairs Property Condition Assessment](https://www.tdhca.state.tx.us/property-for-sale/docs/ROFR-Canterbury-Crossing/94067_Property-Condition-Assessment.pdf)
- [U.S. Army ERDC Roof Condition Index Survey](https://erdc-library.erdc.dren.mil/items/81b728f7-8024-4ef8-e053-411ac80adeb3/full)

These sources were selected because they are public, technically relevant, and
contain condition observations, recommendations, cost context, or building-level
comparisons that the product is intended to structure. Their content is not
redistributed in this repository.

## Technical Decisions and Trade-offs

- **Streamlit instead of React:** faster delivery of a usable Asset Manager dashboard.
  A production UI would likely be React with a separate API.
- **SQLite instead of a data platform:** appropriate for one-user MVP scale and easy
  to inspect during review.
- **FTS5 instead of ChromaDB:** simpler, deterministic retrieval for small reports.
- **Ollama by default:** local processing is a better starting point for potentially
  confidential inspection reports and does not require API billing.
- **Explicit provider selection:** OpenAI remains available for accuracy comparison,
  but a local failure never silently sends report data to a cloud provider.
- **Pre-extraction suitability check:** proposals and administrative documents are
  stored for review but are not assigned a misleading building risk score.
- **Original file stored in SQLite:** the MVP can synchronize extracted page text and
  summaries with the uploaded PDF or text file without a separate object store.
- **Asset Manager workflow:** portfolio overview, building comparison, report analysis,
  uploads, and assistant queries all reuse the same structured findings.
- **SQL portfolio intelligence:** cross-building KPIs come from structured,
  inspectable queries rather than an LLM-generated answer.
- **Manifest-driven public data collection:** a small downloader makes the evaluation
  corpus reproducible without committing third-party PDFs to the repository.
- **Structured LLM output plus validation:** source quotes are accepted only when
  they occur on the claimed page, reducing unsupported extractions.
- **Rules for priority scoring:** the score is explainable and testable. It is a
  review aid, not an engineering risk model.
- **No OCR in the MVP:** scanned PDFs are detected and rejected with a clear message.
  OCR quality, page coordinates, tables, and image extraction require dedicated
  evaluation before production use.

## AI Limits

The system can miss findings, merge observations, assign the wrong category, or
overstate severity. Report wording alone may not contain enough information to judge
risk. Inspectors must review the source evidence and can confirm or reject each
extraction. Answers are limited to retrieved report text and should not be treated as
professional advice. Local model quality and latency depend on the selected Ollama
model and the reviewer's RAM, CPU, and GPU.

## Evaluation Plan

Before production, create a labeled set of public reports with defect category,
location, action, page, and evidence quote. Measure:

- defect extraction precision and recall;
- page and quote citation correctness;
- severity agreement with inspectors;
- retrieval recall for representative questions;
- correction rate and review time saved.
- portfolio query correctness against expected building rankings and defect counts.

The tests in this repository cover the deterministic pipeline, bounded risk score,
and storage workflow. They are not a model-quality evaluation.

## Production Tomorrow vs. Throw Away

Keep tomorrow:

- the structured defect schema;
- evidence-first review workflow;
- SQLite schema as a prototype of the domain model;
- transparent scoring interface and human review status.
- deterministic portfolio aggregations over structured defects.

Replace before production:

- Streamlit UI;
- rule-only fallback extraction;
- reliance on a single unbenchmarked LLM provider or model;
- process-local report processing;
- FTS-only retrieval;
- local file database and environment-based secrets.

## Three-Month Direction

The next version would add asynchronous ingestion, OCR with page coordinates,
side-by-side PDF evidence highlighting, role-based access, inspector corrections as
evaluation data, hybrid retrieval, richer building metadata, historical report
linkage, recurring defect analysis, cost normalization, and an API-backed React
interface. Any automated severity or compliance feature would be developed with
inspectors and validated against a labeled benchmark.

## Repository Structure

```text
app.py                 Streamlit product UI
building_risk/         pipeline, AI logic, risk rules, models, and storage
data/                  synthetic demo report and public source manifest
tests/                 focused unit and workflow tests
```

## Submission Notes

- No confidential SECO data is used.
- Public PDFs are downloaded reproducibly from `data/public_report_sources.csv` and
  are intentionally not committed.
- Local SQLite state, uploaded PDFs, virtual environments, and secrets are ignored.
- The app defaults to local Ollama. OpenAI is optional and explicit.
- The product is an MVP decision-support tool, not a compliance or safety authority.

## Test

```bash
pytest
```
