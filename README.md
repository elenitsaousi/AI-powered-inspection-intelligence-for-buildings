# Building Risk Intelligence Assistant

A small inspection intelligence product that turns technical building assessment
reports into a traceable defect register and a prioritized human review queue.

## Problem and User

Building inspectors spend time reading long condition reports, finding defect
observations, locating recommendations, and deciding which passages deserve attention
first. The primary user is a **building inspector** who needs a faster first pass
without losing the evidence required for a technical decision.

The product extracts explicit defects, links every defect to its source page and
quote, applies a transparent priority score, and supports evidence-backed questions.
It does **not** make compliance or safety determinations.

This is relevant to SECO because inspection reports, technical assessments, and
defect observations are valuable but mostly unstructured. A reviewable structured
layer makes that information easier to search, compare, and reuse.

## Product Scope

- Upload PDF or UTF-8 text reports.
- Detect documents that are outside the building inspection domain before extraction.
- Extract and clean page text.
- Extract defect category, location, severity, action, page, quote, and confidence.
- Store reports, pages, defects, review status, and risk assessments in SQLite.
- Search report text with SQLite FTS5 and answer questions with citations.
- Review a selected page with a cached AI summary beside the original uploaded file.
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

Upload `data/sample_condition_report.txt` for a quick demo.

The default `AI_PROVIDER=ollama` processes report text locally through Ollama's
`/api/chat` endpoint. Ollama receives a Pydantic JSON Schema for defect extraction,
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
back to the deterministic extractor so the review workflow remains usable.

## Data Sources

The committed sample is synthetic so the repository remains small, safe, and
reproducible. It is designed to resemble common condition assessment observations,
but it is not an engineering report.

Useful public documents for manual evaluation include:

- [US Forest Service: condition assessment of wood members in a historic building](https://research.fs.usda.gov/treesearch/67610)
- [US Forest Service: condition assessment of the Northern Climatic Research House](https://research.fs.usda.gov/treesearch/68712)
- [ICC Existing Building Condition Assessment Guide draft](https://www.iccsafe.org/wp-content/uploads/Existing_Bldg_Insp_Guide_Public_Comment_Draft_24_03-11.pdf)

These sources were selected because they are public, technically relevant, and
contain the kind of condition observations or assessment context the product is
intended to structure. Their content is not redistributed in this repository.

## Technical Decisions and Trade-offs

- **Streamlit instead of React:** faster delivery of a usable inspector workflow.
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
- **Structured LLM output plus validation:** source quotes are accepted only when
  they occur on the claimed page, reducing unsupported extractions.
- **Rules for priority scoring:** the score is explainable and testable. It is a
  review aid, not an engineering risk model.
- **No OCR in the MVP:** scanned PDFs are detected and rejected with a clear message.
  OCR quality, page coordinates, tables, and image extraction require dedicated
  evaluation before production use.

## AI Limits

The system can miss defects, merge observations, assign the wrong category, or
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

The tests in this repository cover the deterministic pipeline, bounded risk score,
and storage workflow. They are not a model-quality evaluation.

## Production Tomorrow vs. Throw Away

Keep tomorrow:

- the structured defect schema;
- evidence-first review workflow;
- SQLite schema as a prototype of the domain model;
- transparent scoring interface and human review status.

Replace before production:

- Streamlit UI;
- rule-only fallback extraction;
- reliance on a single unbenchmarked LLM provider or model;
- process-local report processing;
- report-level FTS-only retrieval;
- local file database and environment-based secrets.

## Three-Month Direction

The next version would add asynchronous ingestion, OCR with page coordinates,
side-by-side PDF evidence highlighting, role-based access, inspector corrections as
evaluation data, hybrid retrieval, portfolio-level defect trends, and an API-backed
React interface. Any automated severity or compliance feature would be developed
with inspectors and validated against a labeled benchmark.

## Repository Structure

```text
app.py                 Streamlit product UI
building_risk/         pipeline, AI logic, risk rules, models, and storage
data/                  synthetic demo report; runtime SQLite database is ignored
tests/                 focused unit and workflow tests
```

## Test

```bash
pytest
```
