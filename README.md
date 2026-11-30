# PharmaLead AI — Intelligent Life Sciences Lead Qualification, Assignment & Opportunity Acceleration

PharmaLead AI is an end-to-end full-stack web platform built for the **Life Sciences & Pharmaceutical Industry** to automate omnichannel lead capture, NLP enrichment, explainable AI qualification, territory-aware representative assignment, duplicate detection, generative AI opportunity acceleration, and DPDP Act 2023 / UCPMP 2024 compliance.

## Architecture Overview

```
+-------------------------------------------------------------------+
|                  Frontend SPA (HTML5 / CSS3 / ES Modules)         |
|  - Executive Dashboard & SVG Analytics   - Lead 360 & SHAP Drawer |
|  - Multimodal NLP Capture & Upload       - SciPy Assignment Hub   |
|  - Duplicate Golden-Record Merge         - GenAI Copilot & Sim    |
|  - DPDP & UCPMP Compliance Center        - Scoring Rules Engine   |
+---------------------------------+---------------------------------+
                                  | REST / JWT (HTTP + JSON)
+---------------------------------v---------------------------------+
|                   FastAPI Backend (backend/app/main.py)           |
|  Routers: auth | leads | assignment | duplicates | copilot        |
|           compliance | analytics | settings                       |
|  Services & AI Engines:                                           |
|  - enrichment_service.py : Multimodal EN/KN/HI NLP & validation   |
|  - scoring_service.py    : 7-Rule Engine + LogisticRegression SHAP|
|  - assignment_service.py : Hard filters + SciPy linear_sum_assign |
|  - dedupe_service.py     : Blocking + RapidFuzz + TF-IDF cosine   |
|  - stalled_service.py    : Stage survival benchmarks & alerts     |
|  - genai_service.py      : Copilot briefs, drafts & RBAC Q&A      |
|  - compliance_service.py : DPDP 2023 consent/erasure & UCPMP 2024 |
+---------------------------------+---------------------------------+
                                  | SQLAlchemy 2.0 ORM
+---------------------------------v---------------------------------+
|         SQLite / PostgreSQL Database + Excel/CSV Seed Data        |
|   data/input/PharmaLeadAI_500_Lead_Dataset_Cleaned.xlsx (500 leads|
|   20 reps, 6 territories, 12 pharmaceutical products)             |
+-------------------------------------------------------------------+
```

## Quick Start (Local)

1. **Install Python dependencies** (Python 3.11+):
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

2. **Configure environment (optional)**:
   Copy `backend/.env.example` to `backend/.env` and customize `JWT_SECRET`, `DEMO_PASSWORD`, or optional `LLM_PROVIDER` (`none` | `gemini` | `openai`).

3. **Run the full-stack server**:
   ```bash
   cd backend
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   Or double-click `start_app.bat` on Windows.

4. **Open in Browser**:
   - **Web Application**: `http://localhost:8000`
   - **Interactive OpenAPI / Swagger Docs**: `http://localhost:8000/docs`

## Demo Accounts

Default demo password (configurable via `DEMO_PASSWORD` in `.env`): `PharmaDemo2026!`

| Username | Role | Scope |
|---|---|---|
| `manager` | Sales Manager | Full pipeline, batch assignment, duplicates, What-If simulator |
| `compliance` | Compliance Officer | DPDP consent, UCPMP guardrails, Right to Erasure, audit trail |
| `admin` | Administrator | Full platform access + configurable scoring rules |
| `rep001` .. `rep020` | Field Sales Rep | Isolated to leads assigned to their `rep_id` |

## Testing

```bash
cd backend
pytest -v
```
