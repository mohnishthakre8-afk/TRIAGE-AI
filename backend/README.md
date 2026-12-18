# TRIAGE AI Flask backend

## Run on Windows
Open VS Code terminal in this `backend` folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m flask --app app:create_app create-user --email admin@example.test --role admin
python app.py
```

The password is entered through a hidden prompt and must be at least 12 characters. Open `http://127.0.0.1:5000` and sign in. The server binds to localhost by default. Use `--role doctor` or `--role nurse` to create additional accounts; doctors are read-only, while nurses and admins may perform triage/review actions.

`GET /api/health` is public and contains no patient data. All patient and audit APIs require sign-in. Write requests require a session CSRF token in the `X-CSRF-Token` header.

## Endpoints
- `GET /api/health` — server status
- `GET /api/auth/csrf` — obtain a CSRF token for sign-in
- `POST /api/auth/login` — sign in with email/password and CSRF header
- `GET /api/auth/me` — current account and role
- `POST /api/auth/logout` — sign out with CSRF header
- `GET /api/patients` — list saved patients
- `POST /api/patients` — register a patient
- `POST /api/triage/assess` — assess and save synthetic demo case; accepts JSON or multipart form data with optional `photo`
- `GET /api/patients/<patient_id>/photo` — retrieve the saved profile photo
- `POST /api/patients/<patient_id>/photo` — upload or replace an existing patient's photo
- `POST /api/patients/<patient_id>/review` — save Confirmed / Overridden / Abstained demo review
- `GET /api/audit` — audit history

The browser UI and API are same-origin. Password hashes are stored in SQLite; no default account or public sign-up route exists. Sign-in failures are throttled by account and source IP, write APIs enforce CSRF, and doctors cannot mutate records. In production mode, the session cookie is Secure, the secret key and an explicit database path are required, and the database must be marked as a newly initialized synthetic demo database.

### Short-lived ngrok demo

From the repository root, one-time setup and launch are available through:

```powershell
$env:NGROK_AUTHTOKEN = "<your-ngrok-authtoken>"
.\scripts\start-ngrok.ps1 -SetupOnly
.\scripts\start-ngrok.ps1
```

The launch script creates an isolated synthetic database and starts Flask on port 5001 before opening the ngrok tunnel. Use `Ctrl+C` to stop both.

Never point a tunnel at the regular `triageai.db`; it may contain private records. From this `backend` folder, use a fresh database and a strong secret in the same PowerShell session:

```powershell
$env:APP_ENV = "production"
$env:TRIAGE_SECRET_KEY = (python -c "import secrets; print(secrets.token_urlsafe(48))")
$env:TRIAGE_DATABASE_PATH = (Join-Path (Get-Location) "triageai-tunnel-demo.db")
$env:TRIAGE_TRUST_PROXY = "1"
python -m flask --app app:create_app create-user --email demo-admin@example.test --role admin
python -m flask --app app:create_app run --host 127.0.0.1 --port 5001
```

`TRIAGE_TRUST_PROXY=1` trusts one local reverse proxy (ngrok) to forward the client IP for sign-in throttling; do not enable it when directly exposing Flask. In another terminal, run `ngrok http 5001`. Use only synthetic data, do not share the sign-in credentials, and stop the tunnel when finished. This development server is for a short demonstration, not production deployment.

Profile photos must be valid JPEG or PNG images, no larger than 5 MB or 4096 × 4096 pixels. They are decoded and re-encoded before being stored in SQLite; EXIF metadata is not retained. Upload synthetic images only.

### Example assessment JSON
```json
{
  "patient_id": "DEMO001",
  "name": "Synthetic Example",
  "age": 45,
  "symptoms": "Chest discomfort and breathlessness",
  "bp": "90/60",
  "hr": 115,
  "spo2": 88,
  "temp": 37,
  "rr": 22
}
```

The API creates `triageai.db` automatically on first run. The local database is ignored by Git because it may contain patient data; the schema and database code are included in the repository.

## Important
The triage rules and thresholds are illustrative placeholders only, not a validated clinical protocol. Use synthetic data only. Never use this prototype to diagnose, prioritize, route, or treat real patients. Real deployment requires clinician-approved rules, validation, privacy/security controls, production hosting, and regulatory review.

Run focused backend tests from the project root with `python -m unittest discover -s backend/tests`.
