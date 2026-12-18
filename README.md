# TRIAGE AI

TRIAGE AI is an authenticated synthetic-data prototype for patient intake and triage workflows. It includes a static frontend, a Flask API, and SQLite persistence.

> **Safety notice:** This is not a clinical or production system. Use synthetic data only; never enter real patient information. Triage rules are illustrative and are not medical advice or a validated protocol. Passwordless evaluator access uses a fresh, isolated, disposable synthetic database.

## Features

- Email/password sign-in with admin, nurse, and read-only doctor roles
- Optional passwordless evaluator access to disposable synthetic demo data
- CSRF-protected writes, secure production cookies, and throttled sign-in failures
- Patient intake form with optional JPEG/PNG profile photo and vital signs
- Upload or change photos directly from patient avatars in the queue
- Illustrative, explainable triage suggestions
- Nurse confirmation, override, and abstention workflow
- SQLite-backed patient, photo, assessment, review, and audit records
- Audit history export to CSV

## Run locally on Windows

Copy `.env.example` to `.env` and keep `DEMO_MODE=false` for normal development. The existing sign-in flow and local database remain unchanged.

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Create the initial account in the `backend` folder (the password is entered through a hidden terminal prompt):

```powershell
python -m flask --app app:create_app create-user --email admin@example.test --role admin
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) and sign in. The public health endpoint is at [http://127.0.0.1:5000/api/health](http://127.0.0.1:5000/api/health). The CLI can also create `doctor` and `nurse` accounts. Doctors are read-only; nurses and admins can perform triage and review actions. There is no public account-registration endpoint.

The backend creates `backend/triageai.db` on first run. This local database is intentionally excluded from Git because it can contain patient information; the database schema and application code are included.

Optional profile photos are limited to JPEG/PNG files up to 5 MB, validated and re-encoded, then stored in SQLite. Use synthetic photos only.

## Short-lived ngrok demonstration

From the repository root, copy `.env.example` to `.env`, set `DEMO_MODE=true`, and configure ngrok once:

```powershell
Copy-Item .env.example .env
# Edit .env and set DEMO_MODE=true
$env:NGROK_AUTHTOKEN = "<your-ngrok-authtoken>"
.\scripts\start-ngrok.ps1 -SetupOnly
```

Then start the isolated synthetic-data demo and tunnel:

```powershell
.\scripts\start-ngrok.ps1
```

The launcher generates an ephemeral secret and a fresh temporary database with synthetic sample cases, then removes that database when stopped. The `Continue to Demo` button opens the intake and photo workflow on that disposable synthetic data; the standard password sign-in flow remains unchanged for configured accounts. It refuses to start unless `DEMO_MODE=true` and never reuses `triageai.db` or an existing demo database. Stop both services with `Ctrl+C`; do not enter real patient information. This Flask development server is not suitable for production hosting.

## Project layout

- `frontend/` — HTML, CSS, and JavaScript interface
- `backend/app.py` — Flask application and API
- `backend/database.py` — SQLite schema and connection helpers
- `backend/triage_engine.py` — illustrative demo assessment rules
- `backend/requirements.txt` — Python dependencies

See [backend/README.md](backend/README.md) for API endpoints and an example request.

Run backend tests from the project root with `python -m unittest discover -s backend/tests`.

## Before any real-world use

The triage rules require clinician review and validation. Real clinical deployment requires a validated protocol, privacy and security controls, production hosting, and regulatory review. These safeguards do not make this prototype suitable for real patient data or clinical use.
