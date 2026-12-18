from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from database import init_db, get_db
from triage_engine import assess_patient
from datetime import datetime, timezone
import sqlite3

FRONTEND_DIR = str((__import__("pathlib").Path(__file__).resolve().parent.parent / "frontend"))
app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
CORS(app)  # Local demo only; restrict origins before deployment.
init_db()

@app.get("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")

def now():
    return datetime.now(timezone.utc).isoformat()

def error(message, status=400):
    return jsonify({"error": message}), status

@app.get("/api/health")
def health():
    return jsonify({"status":"ok","service":"TriageAI demo API",
                    "warning":"Synthetic-data prototype only; not for clinical use."})

@app.get("/api/patients")
def patients():
    db=get_db()
    rows=db.execute("""SELECT p.*, a.priority, a.priority_label, a.reasons_json,
        a.missing_json, a.created_at AS assessed_at, r.status AS review_status
        FROM patients p
        LEFT JOIN assessments a ON a.id=(SELECT id FROM assessments WHERE patient_id=p.id ORDER BY id DESC LIMIT 1)
        LEFT JOIN reviews r ON r.id=(SELECT id FROM reviews WHERE patient_id=p.id ORDER BY id DESC LIMIT 1)
        ORDER BY p.created_at DESC""").fetchall()
    return jsonify({"patients":[dict(x) for x in rows]})

@app.post("/api/patients")
def create_patient():
    d=request.get_json(silent=True) or {}
    missing=[k for k in ("patient_id","name","age","symptoms") if d.get(k) in (None,"")]
    if missing: return error("Missing required fields: "+", ".join(missing))
    try: age=int(d["age"])
    except (TypeError,ValueError): return error("Age must be a whole number.")
    if not 0 <= age <= 120: return error("Age must be between 0 and 120.")
    pid=str(d["patient_id"]).strip()
    if not pid or not str(d["name"]).strip() or not str(d["symptoms"]).strip():
        return error("Patient ID, name and symptoms cannot be blank.")
    db=get_db()
    try:
        db.execute("""INSERT INTO patients
        (id,name,age,sex,symptoms,duration,history,bp,hr,spo2,temp,rr,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pid,str(d["name"]).strip(),age,d.get("sex","Not specified"),str(d["symptoms"]).strip(),
         d.get("duration"),d.get("history"),d.get("bp"),d.get("hr"),d.get("spo2"),d.get("temp"),d.get("rr"),now()))
        db.commit()
    except sqlite3.IntegrityError: return error("Patient ID already exists.",409)
    return jsonify({"message":"Patient registered","patient_id":pid}),201

@app.post("/api/triage/assess")
def assess():
    d=request.get_json(silent=True) or {}
    missing=[k for k in ("patient_id","name","age","symptoms") if d.get(k) in (None,"")]
    if missing: return error("Missing required fields: "+", ".join(missing))
    try: age=int(d["age"])
    except (TypeError,ValueError): return error("Age must be a whole number.")
    if not 0 <= age <= 120: return error("Age must be between 0 and 120.")
    try: result=assess_patient(d)
    except ValueError as exc: return error(str(exc))
    pid=str(d["patient_id"]).strip()
    db=get_db()
    try:
        db.execute("""INSERT INTO patients
        (id,name,age,sex,symptoms,duration,history,bp,hr,spo2,temp,rr,created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name,age=excluded.age,sex=excluded.sex,
        symptoms=excluded.symptoms,duration=excluded.duration,history=excluded.history,
        bp=excluded.bp,hr=excluded.hr,spo2=excluded.spo2,temp=excluded.temp,rr=excluded.rr""",
        (pid,str(d["name"]).strip(),age,d.get("sex","Not specified"),str(d["symptoms"]).strip(),
         d.get("duration"),d.get("history"),d.get("bp"),d.get("hr"),d.get("spo2"),d.get("temp"),d.get("rr"),now()))
        cur=db.execute("""INSERT INTO assessments
        (patient_id,priority,priority_label,reasons_json,missing_json,created_at) VALUES (?,?,?,?,?,?)""",
        (pid,result["priority"],result["priority_label"],result["reasons_json"],result["missing_json"],now()))
        db.execute("INSERT INTO audit_log (patient_id,event,details,actor,created_at) VALUES (?,?,?,?,?)",
                   (pid,"Assessment generated",result["priority"]+" suggestion; nurse review required","TriageAI demo engine",now()))
        db.commit()
    except sqlite3.Error:
        db.rollback(); app.logger.exception("Database error")
        return error("Could not save assessment.",500)
    return jsonify({"assessment_id":cur.lastrowid,"patient_id":pid,
        "priority":result["priority"],"priority_label":result["priority_label"],
        "reasons":result["reasons"],"missing":result["missing"],
        "review_required":True,"disclaimer":result["disclaimer"]}),201

@app.post("/api/patients/<patient_id>/review")
def review(patient_id):
    d=request.get_json(silent=True) or {}
    status=d.get("status")
    if status not in {"Confirmed","Overridden","Abstained"}:
        return error("Status must be Confirmed, Overridden or Abstained.")
    actor=str(d.get("actor","Nurse reviewer")).strip() or "Nurse reviewer"
    note=str(d.get("note","")).strip()
    db=get_db()
    if not db.execute("SELECT id FROM patients WHERE id=?",(patient_id,)).fetchone():
        return error("Patient not found.",404)
    db.execute("INSERT INTO reviews (patient_id,status,note,actor,created_at) VALUES (?,?,?,?,?)",
               (patient_id,status,note,actor,now()))
    db.execute("INSERT INTO audit_log (patient_id,event,details,actor,created_at) VALUES (?,?,?,?,?)",
               (patient_id,status,note or "Nurse recorded "+status.lower(),actor,now()))
    db.commit()
    return jsonify({"message":"Review recorded","patient_id":patient_id,"status":status})

@app.get("/api/audit")
def audit():
    rows=get_db().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 500").fetchall()
    return jsonify({"audit":[dict(x) for x in rows]})

if __name__=="__main__":
    app.run(host="0.0.0.0",port=5000,debug=False)
