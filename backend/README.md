# TRIAGE AI Flask backend

## Run on Windows
Open VS Code terminal in this `backend` folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`; no sign-in is required. The server binds to localhost by default.

Test `GET /api/health` in your browser.

## Endpoints
- `GET /api/health` — server status
- `GET /api/patients` — list saved patients
- `POST /api/patients` — register a patient
- `POST /api/triage/assess` — assess and save synthetic demo case; accepts JSON or multipart form data with optional `photo`
- `GET /api/patients/<patient_id>/photo` — retrieve the saved profile photo
- `POST /api/patients/<patient_id>/photo` — upload or replace an existing patient's photo
- `POST /api/patients/<patient_id>/review` — save Confirmed / Overridden / Abstained demo review
- `GET /api/audit` — audit history

These API routes have no authentication. They are intended only for localhost with synthetic data; do not expose this server or use real patient information. The frontend and backend are served from the same origin.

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
The triage rules and thresholds are illustrative placeholders only, not a validated clinical protocol. Use synthetic data only. Never use this prototype to diagnose, prioritize, route, or treat real patients. Real deployment requires clinician-approved rules, validation, authentication, privacy/security controls, production hosting, and regulatory review. Do not deploy this unauthenticated demo.

Run focused backend tests from the project root with `python -m unittest discover -s backend/tests`.
