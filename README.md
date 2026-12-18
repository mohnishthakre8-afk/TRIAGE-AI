# TRIAGE AI

TRIAGE AI is a synthetic-data prototype for nurse-reviewed patient intake and triage workflows. It includes a static frontend, a Flask API, and SQLite persistence.

> **Safety notice:** This project uses illustrative rules and is not a diagnosis, validated triage protocol, or medical advice. Use synthetic data only. Do not use it to assess, prioritize, route, or treat real patients.

## Features

- Patient intake form with optional vital signs
- Illustrative, explainable triage suggestions
- Nurse confirmation, override, and abstention workflow
- SQLite-backed patient, assessment, review, and audit records
- Audit history export to CSV

## Run locally on Windows

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The API health check is at [http://127.0.0.1:5000/api/health](http://127.0.0.1:5000/api/health).

The backend creates `backend/triageai.db` on first run. This local database is intentionally excluded from Git because it can contain patient information; the database schema and application code are included.

## Project layout

- `frontend/` — HTML, CSS, and JavaScript interface
- `backend/app.py` — Flask application and API
- `backend/database.py` — SQLite schema and connection helpers
- `backend/triage_engine.py` — illustrative demo assessment rules
- `backend/requirements.txt` — Python dependencies

See [backend/README.md](backend/README.md) for API endpoints and an example request.

## Before any real-world use

The triage rules require clinician review and validation. A real deployment would also require appropriate authentication, privacy and security controls, restricted CORS, production hosting, and regulatory review. The development server is not intended for production.
