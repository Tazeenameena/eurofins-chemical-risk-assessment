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
- 🔎 Retrieval-augmented generation (RAG): hybrid BM25 + BGE/FAISS retrieval over SDS sections, with a cited source for every field
- 🤖 AI extraction of 16 safety fields with strict no-hallucination behaviour and automatic grounding checks
- 📚 Laboratory knowledge base (SOPs, approved assessments) used for lab-practice wording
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
│   ├── extractor.py             # RAG extraction with citations + grounding checks
│   ├── rag/                     # Retrieval-augmented generation
│   │   ├── chunking.py          #   SDS-section-aware chunking (source, section, page)
│   │   ├── embeddings.py        #   BGE embeddings + cross-encoder reranker
│   │   ├── index.py             #   Hybrid BM25 + FAISS index, reciprocal rank fusion
│   │   ├── knowledge_base.py    #   Indexes knowledge_base/ (SOPs, approved RAs)
│   │   └── retriever.py         #   Per-field retrieval, labelled context for the LLM
│   ├── llm.py                   # OpenAI calls (model, retries, error messages)
│   ├── eurofins_template.py     # Fills the Eurofins HSF25 form cell by cell
│   ├── risk_engine.py           # Laboratory risk section builder
│   ├── template_filler.py       # Word placeholder replacement & appendix
│   └── database.py              # SQLite history layer
├── data/                        # SQLite database (created at runtime)
├── outputs/                     # Generated documents (created at runtime)
├── assets/                      # Sample template, etc.
├── knowledge_base/              # SOPs, approved assessments, reference docs (RAG)
├── tests/                       # pytest suite for the RAG pipeline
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

### 2. Retrieval (RAG)
The documents are split at the 16 GHS SDS section headings and then into ~300-token
chunks that keep their file name, section and page. Each chunk is indexed twice:

- **BM25** keyword search — best for exact tokens such as `H319`, `P305+P351+P338`, `67-56-1`
- **Dense search** — BGE embeddings (`BAAI/bge-base-en-v1.5`) in a FAISS index — best for paraphrased text

For each of the 16 fields a field-specific query is run against both, the two rankings are
merged with reciprocal rank fusion (k = 60), chunks from the SDS section where that field
normally lives get a bonus, and the top candidates are reordered by a cross-encoder
(`BAAI/bge-reranker-base`). The selected passages are labelled `[S1]`, `[S2]`, …

Documents in `knowledge_base/` (SOPs, approved assessments) are retrieved the same way,
labelled `[K1]`, `[K2]`, … and used **only** for laboratory-practice wording in the form —
never for hazard data.

### 3. AI extraction with citations
The LLM receives the labelled passages and a strict prompt. It:

- Returns a JSON object with the 16 required fields, each with the labels of the passages it used
- Uses only information present in the passages
- Writes `"Not specified in manufacturer document."` for any missing field — **never invents information**

A grounding check then runs on the answer:

- a value with no valid citation is removed and flagged on the review screen;
- H-/P-/EUH-codes and CAS numbers that do not occur anywhere in the uploaded documents are removed and flagged.

The review screen shows the cited passages (file · SDS section · page) under each field.

There is no non-AI fallback: if the API key is missing, out of credit, or the model is unavailable, the app shows the reason and does not count the assessment against the user's free trial.

### 4. Laboratory risk sections
The risk engine derives:

- **Severity** — from the strongest H-statement (heuristic 1–5)
- **Likelihood** — from the number of credible exposure routes
- **Risk rating** — Severity × Likelihood mapped to Low / Medium / High
- **Residual risk** — boilerplate scaled to the rating
- Composed text sections for Use, Storage, Waste, Spill, PPE and Emergency, blending manufacturer text with standard laboratory wording

### 5. Review and edit
Every extracted field and every derived section is editable in the UI before the final document is generated. This is critical: AI output is a draft, not the final record.

### 6. Template filling
The filler supports four placeholder syntaxes inside your template:

| Syntax | Example |
|---|---|
| Double braces | `{{product_name}}` |
| Angle brackets | `<product_name>` |
| Double angle | `<<product_name>>` |
| Square brackets | `[product_name]` |

Matching is case-insensitive. Both body paragraphs, table cells, and headers/footers are scanned.

Regardless of whether placeholders are present, the app always appends a full **Appendix A — AI-extracted chemical safety data** containing every field and the assessment metadata, so the output is never incomplete.

### 7. History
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

## RAG configuration

| Variable | Default | Meaning |
|---|---|---|
| `RAG_EMBEDDINGS` | `local` | `local` (BGE on this machine), `openai` (text-embedding-3-small) or `none` (BM25 only) |
| `RAG_EMBEDDING_MODEL` | `BAAI/bge-base-en-v1.5` | Any sentence-transformers model, e.g. `BAAI/bge-small-en-v1.5` for a smaller server |
| `RAG_RERANK` | `1` | `0` turns the cross-encoder reranker off (faster on small CPUs) |
| `RAG_RERANK_MODEL` | `BAAI/bge-reranker-base` | Cross-encoder used for reranking |

The models download automatically on first use (about 1.5 GB together) and are baked into
the Docker image at build time. If they cannot be loaded, retrieval falls back to BM25
and the Settings page says why.

Run the tests (no API key or model download needed):

```bash
python -m pytest tests -q
```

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
