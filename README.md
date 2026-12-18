# TRIAGE AI

TRIAGE AI is an authenticated synthetic-data prototype for patient intake and triage workflows. It includes a static frontend, a Flask API, and SQLite persistence.

> **Safety notice:** This is not a clinical or production system. Use synthetic data only; never enter real patient information. Triage rules are illustrative and are not medical advice or a validated protocol. A short-lived ngrok demo still makes the sign-in page reachable from the internet; use a strong unique password and close the tunnel when finished.

## Features

- Email/password sign-in with admin, nurse, and read-only doctor roles
- CSRF-protected writes, secure production cookies, and throttled sign-in failures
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

Create the initial account in the `backend` folder (the password is entered through a hidden terminal prompt):

```powershell
python -m flask --app app:create_app create-user --email admin@example.test --role admin
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) and sign in. The public health endpoint is at [http://127.0.0.1:5000/api/health](http://127.0.0.1:5000/api/health). The CLI can also create `doctor` and `nurse` accounts. Doctors are read-only; nurses and admins can perform triage and review actions. There is no public account-registration endpoint.

The backend creates `backend/triageai.db` on first run. This local database is intentionally excluded from Git because it can contain patient information; the database schema and application code are included.

Optional profile photos are limited to JPEG/PNG files up to 5 MB, validated and re-encoded, then stored in SQLite. Use synthetic photos only.

## Short-lived ngrok demonstration

From the repository root, configure ngrok once:

```powershell
$env:NGROK_AUTHTOKEN = "<your-ngrok-authtoken>"
.\scripts\start-ngrok.ps1 -SetupOnly
```

Then start the isolated synthetic-data demo and tunnel:

```powershell
.\scripts\start-ngrok.ps1
```

The script creates `backend/triageai-tunnel-demo.db` and prompts once for a strong demo-admin password. Run it with synthetic data only and stop it with `Ctrl+C`.

Only use a new, empty database for a tunnel. Production mode refuses the normal local database path and refuses an existing database unless it was first initialized as a synthetic demo database. Keep the following terminal open so the secret remains available:

```powershell
cd backend
$env:APP_ENV = "production"
$env:TRIAGE_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(48))")
$env:TRIAGE_DATABASE_PATH = (Join-Path (Get-Location) "triageai-tunnel-demo.db")
$env:TRIAGE_TRUST_PROXY = "1"
python -m flask --app app:create_app create-user --email demo-admin@example.test --role admin
python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
```

Create the account password in the hidden prompt. `TRIAGE_TRUST_PROXY=1` is for the single local ngrok proxy so login throttling can distinguish client IPs; do not set it when directly exposing Flask. In a separate terminal, start `ngrok http 5001`, then sign in through the HTTPS forwarding URL. Keep the database synthetic-only, do not share credentials, and stop ngrok and Flask after the demo. This Flask development server is not suitable for production hosting.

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
