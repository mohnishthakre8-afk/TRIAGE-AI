# TRIAGE AI Flask backend

## Run on Windows
Open VS Code terminal in this `backend` folder:

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open the frontend at `http://127.0.0.1:5000`. The API base URL is also `http://127.0.0.1:5000`.

Test `GET /api/health` in your browser.

## Endpoints
- `GET /api/health` — server status
- `POST /api/patients` — register patient
- `GET /api/patients` — list saved patients
- `POST /api/triage/assess` — assess and save synthetic demo case
- `POST /api/patients/<patient_id>/review` — save Confirmed / Overridden / Abstained nurse review
- `GET /api/audit` — audit history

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
The frontend is wired to these endpoints. The triage rules and thresholds are illustrative placeholders only, not a validated clinical protocol. Use synthetic data only. Never use this prototype to diagnose, prioritize, route, or treat real patients. Real deployment requires clinician-approved rules, validation, authentication, privacy/security controls, production hosting, and regulatory review. Before deployment, restrict CORS and use a production WSGI server.
