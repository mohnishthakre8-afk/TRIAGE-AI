# TRIAGE AI

TRIAGE AI is a synthetic-data, local demo for patient intake and triage workflows. It includes a static frontend, a Flask API, and SQLite persistence. Sign-in is disabled in this demo.

> **Safety notice:** This unauthenticated demo is intended for localhost only. Anyone who can access it can view or change its data. It uses illustrative rules and is not a diagnosis, validated triage protocol, or medical advice. Use synthetic data only. Never expose it to a network or use it to assess, prioritize, route, or treat real patients.

## Features

- Direct dashboard access for local demonstration
- Patient intake form with optional JPEG/PNG profile photo and vital signs
- Upload or change photos directly from patient avatars in the queue
- Illustrative, explainable triage suggestions
- Nurse confirmation, override, and abstention workflow
- SQLite-backed patient, photo, assessment, review, and audit records
- Audit history export to CSV

## Run locally on Windows

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000); the dashboard loads directly without sign-in. The API health check is at [http://127.0.0.1:5000/api/health](http://127.0.0.1:5000/api/health).

The backend creates `backend/triageai.db` on first run. This local database is intentionally excluded from Git because it can contain patient information; the database schema and application code are included.

Optional profile photos are limited to JPEG/PNG files up to 5 MB, validated and re-encoded, then stored in SQLite. Use synthetic photos only.

## Project layout

- `frontend/` — HTML, CSS, and JavaScript interface
- `backend/app.py` — Flask application and API
- `backend/database.py` — SQLite schema and connection helpers
- `backend/triage_engine.py` — illustrative demo assessment rules
- `backend/requirements.txt` — Python dependencies

See [backend/README.md](backend/README.md) for API endpoints and an example request.

Run backend tests from the project root with `python -m unittest discover -s backend/tests`.

## Before any real-world use

The triage rules require clinician review and validation. A real deployment would also require authentication, privacy and security controls, restricted CORS, production hosting, and regulatory review. The unauthenticated demo server must not be used in production.
