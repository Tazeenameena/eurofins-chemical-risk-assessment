# AI Chemical Risk Assessment Generator

A professional Streamlit web application for medical laboratories that extracts chemical safety information from manufacturer documents (SDS, MSDS, IFU, product inserts, technical sheets) and auto-fills a user-supplied Word risk-assessment template.

Designed to support documentation workflows under **ISO 15189**, **COSHH**, **UKAS**, and **INAB**.

> **⚠ Important** — This tool is for documentation support only.
> AI-generated risk assessments must be reviewed and approved by a competent
> laboratory manager or health and safety officer before use.

---

## Features

- 📄 Upload one or more manufacturer documents (PDF or DOCX)
- 📋 Upload your laboratory's blank Word (.docx) risk assessment template
- 🤖 AI extraction of 16 safety fields with strict no-hallucination behaviour
- 🔬 Auto-generated laboratory-specific risk sections (storage, spill, PPE, emergency, severity, likelihood, rating)
- ✏ Editable review screen — full control before final output
- 📥 Editable Word output with a structured AI-extracted-data appendix
- 🗃 SQLite assessment history with searchable previous records
- 🔒 API keys kept securely in `.env`, never committed
- 🐳 Optional Docker deployment

---

## Project structure

```
chem_risk_app/
├── app.py                       # Streamlit entry point
├── modules/
│   ├── __init__.py
│   ├── document_reader.py       # PDF / DOCX text extraction
│   ├── extractor.py             # AI chemical-data extraction
│   ├── llm.py                   # OpenAI calls (model, retries, error messages)
│   ├── eurofins_template.py     # Fills the Eurofins HSF25 form cell by cell
│   ├── risk_engine.py           # Laboratory risk section builder
│   ├── template_filler.py       # Word placeholder replacement & appendix
│   └── database.py              # SQLite history layer
├── data/                        # SQLite database (created at runtime)
├── outputs/                     # Generated documents (created at runtime)
├── assets/                      # Sample template, etc.
├── requirements.txt
├── .env.example                 # Copy to .env and configure
├── .gitignore
├── Dockerfile                   # Optional Docker deployment
└── README.md
```

---

## Setup — local

### 1. Prerequisites

- Python **3.10+**
- An OpenAI API key (required — documents are processed by the AI; without a key the app shows an error instead of producing a draft). Set `OPENAI_MODEL` to choose the model (default `gpt-4o-mini`).

### 2. Clone and install

```bash
git clone <your-repo-url> chem_risk_app
cd chem_risk_app

python -m venv .venv
source .venv/bin/activate           # macOS / Linux
# .venv\Scripts\activate            # Windows

pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
# then edit .env and add your OPENAI_API_KEY
```

### 4. Run

```bash
streamlit run app.py
```

The app opens at <http://localhost:8501>.

---

## Setup — Docker

```bash
docker build -t chem-risk-app .
docker run --rm -p 8501:8501 --env-file .env chem-risk-app
```

Then browse to <http://localhost:8501>.

---

## How it works

### 1. Upload documents
Upload one or more SDS / IFU / technical sheets. The app reads PDFs with PyMuPDF (falling back to pdfplumber) and DOCX files with python-docx, preserving both paragraph and table content.

### 2. AI extraction
The combined text is sent to the LLM with a strict prompt that:

- Returns a JSON object with the 16 required fields
- Uses only information present in the source text
- Writes `"Not specified in manufacturer document."` for any missing field — **never invents information**

There is no non-AI fallback: if the API key is missing, out of credit, or the model is unavailable, the app shows the reason and does not count the assessment against the user's free trial.

### 3. Laboratory risk sections
The risk engine derives:

- **Severity** — from the strongest H-statement (heuristic 1–5)
- **Likelihood** — from the number of credible exposure routes
- **Risk rating** — Severity × Likelihood mapped to Low / Medium / High
- **Residual risk** — boilerplate scaled to the rating
- Composed text sections for Use, Storage, Waste, Spill, PPE and Emergency, blending manufacturer text with standard laboratory wording

### 4. Review and edit
Every extracted field and every derived section is editable in the UI before the final document is generated. This is critical: AI output is a draft, not the final record.

### 5. Template filling
The filler supports four placeholder syntaxes inside your template:

| Syntax | Example |
|---|---|
| Double braces | `{{product_name}}` |
| Angle brackets | `<product_name>` |
| Double angle | `<<product_name>>` |
| Square brackets | `[product_name]` |

Matching is case-insensitive. Both body paragraphs, table cells, and headers/footers are scanned.

Regardless of whether placeholders are present, the app always appends a full **Appendix A — AI-extracted chemical safety data** containing every field and the assessment metadata, so the output is never incomplete.

### 6. History
Every generated assessment is stored in `data/assessments.db` (SQLite). The history page lets you browse past records and view their full JSON snapshot.

---

## Supported placeholders

```
{{product_name}}             {{manufacturer}}            {{intended_use}}
{{hazard_classification}}    {{signal_word}}             {{h_statements}}
{{p_statements}}             {{ppe_requirements}}        {{storage_conditions}}
{{spill_procedure}}          {{first_aid}}               {{waste_disposal}}
{{fire_hazards}}             {{ingredients}}             {{exposure_routes}}
{{environmental_hazards}}    {{use_in_laboratory}}       {{storage}}
{{waste_disposal_lab}}       {{spill_management}}        {{ppe_lab}}
{{emergency_controls}}       {{severity}}                {{likelihood}}
{{risk_rating}}              {{residual_risk}}           {{assessment_date}}
{{assessment_id}}
```

---

## Compliance notes

This application is a **documentation support tool**. It does not:

- Replace competent professional judgement
- Constitute regulatory advice
- Perform formal CLP / GHS hazard classification
- Replace any element of an ISO 15189 quality management system

All generated documents must be reviewed, edited where necessary, and formally approved by a competent person (laboratory manager, quality manager, health and safety officer) before being placed in the laboratory QMS.

The heuristic risk-score components use a conservative 5×5 matrix common in laboratory practice but are not a regulatory classification — they exist only to suggest starting values for human review.

---

## Troubleshooting

**LLM extraction is producing empty fields**
The PDF may be image-based (scanned). Add OCR (e.g. via `ocrmypdf`) before uploading, or paste the text into a Word document.

**`PyMuPDF` import error**
On some Linux distributions you may need `apt install libmupdf-dev`. The Dockerfile handles this for you.

**Streamlit shows "OPENAI_API_KEY not configured"**
Make sure your `.env` file is in the project root (same directory as `app.py`) and that you ran `streamlit run app.py` from that directory.

**Generated document doesn't show replacements**
Check your placeholder syntax — it must match one of the four supported formats. Run an assessment anyway — the structured appendix at the end of the document always contains all the data.

---

## Licence

Provided as documentation-support tooling. Use is subject to your laboratory's quality management and regulatory obligations.
