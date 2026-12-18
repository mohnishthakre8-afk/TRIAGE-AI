from io import BytesIO
import os
import sqlite3
import warnings
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, Response, current_app, jsonify, redirect, request, send_from_directory
from flask_cors import CORS
from PIL import Image, ImageOps, UnidentifiedImageError

if __package__:
    from .database import close_db, get_db, init_db
    from .triage_engine import assess_patient
else:
    from database import close_db, get_db, init_db
    from triage_engine import assess_patient

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
DEMO_ACTOR = "Local demo user"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_PHOTO_DIMENSION = 4096
MAX_TEXT_LENGTHS = {
    "patient_id": 50,
    "name": 200,
    "symptoms": 5000,
    "duration": 100,
    "history": 5000,
    "sex": 40,
    "bp": 20,
}


def now():
    return datetime.now(timezone.utc).isoformat()


def error(message, status=400):
    return jsonify({"error": message}), status


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data


def request_object():
    if request.mimetype == "multipart/form-data":
        return request.form.to_dict()
    return json_object()


def process_patient_photo(upload):
    if upload is None or not upload.filename:
        return None

    content = upload.stream.read(MAX_PHOTO_BYTES + 1)
    if not content:
        raise ValueError("Selected photo is empty.")
    if len(content) > MAX_PHOTO_BYTES:
        raise ValueError("Photo must be 5 MB or smaller.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content)) as source:
                image_format = source.format
                if image_format not in {"JPEG", "PNG"}:
                    raise ValueError("Photo must be a JPEG or PNG image.")
                width, height = source.size
                if (
                    width > MAX_PHOTO_DIMENSION
                    or height > MAX_PHOTO_DIMENSION
                    or width * height > MAX_PHOTO_DIMENSION * MAX_PHOTO_DIMENSION
                ):
                    raise ValueError("Photo dimensions must not exceed 4096 x 4096 pixels.")
                source.load()
                image = ImageOps.exif_transpose(source)
                normalized = None
                try:
                    if image_format == "JPEG":
                        normalized = Image.new("RGB", image.size)
                        normalized.paste(image.convert("RGB"))
                        output_format, mime_type = "JPEG", "image/jpeg"
                    else:
                        mode = "RGBA" if "A" in image.getbands() else "RGB"
                        normalized = Image.new(mode, image.size)
                        normalized.paste(image.convert(mode))
                        output_format, mime_type = "PNG", "image/png"

                    output = BytesIO()
                    if output_format == "JPEG":
                        normalized.save(
                            output, format=output_format, optimize=True, quality=85
                        )
                    else:
                        normalized.save(output, format=output_format, optimize=True)
                finally:
                    if normalized is not None:
                        normalized.close()
                    if image is not source:
                        image.close()
        image_bytes = output.getvalue()
        if len(image_bytes) > MAX_PHOTO_BYTES:
            raise ValueError("Processed photo must be 5 MB or smaller.")
        return {"data": image_bytes, "mime_type": mime_type}
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise ValueError("Photo must be a valid JPEG or PNG image.") from exc


def save_patient_photo(db, patient_id, photo):
    if photo is None:
        return
    db.execute(
        """INSERT INTO patient_photos (patient_id,image_data,mime_type,updated_at)
        VALUES (?,?,?,?)
        ON CONFLICT(patient_id) DO UPDATE SET
        image_data=excluded.image_data,mime_type=excluded.mime_type,updated_at=excluded.updated_at""",
        (patient_id, photo["data"], photo["mime_type"], now()),
    )


def validate_patient(data):
    missing = [
        key
        for key in ("patient_id", "name", "age", "symptoms")
        if data.get(key) in (None, "")
    ]
    if missing:
        return None, "Missing required fields: " + ", ".join(missing)

    patient_id = str(data["patient_id"]).strip()
    name = str(data["name"]).strip()
    symptoms = str(data["symptoms"]).strip()
    if not patient_id or not name or not symptoms:
        return None, "Patient ID, name and symptoms cannot be blank."

    for key, limit in MAX_TEXT_LENGTHS.items():
        value = data.get(key)
        if value is not None and len(str(value)) > limit:
            return None, f"{key.replace('_', ' ').capitalize()} cannot exceed {limit} characters."

    age_value = data["age"]
    if isinstance(age_value, bool):
        return None, "Age must be a whole number."
    try:
        age_number = float(age_value)
    except (TypeError, ValueError):
        return None, "Age must be a whole number."
    if not age_number.is_integer():
        return None, "Age must be a whole number."
    age = int(age_number)
    if not 0 <= age <= 120:
        return None, "Age must be between 0 and 120."

    return (
        {
            "patient_id": patient_id,
            "name": name,
            "age": age,
            "sex": str(data.get("sex", "Not specified")).strip() or "Not specified",
            "symptoms": symptoms,
            "duration": data.get("duration"),
            "history": data.get("history"),
            "bp": data.get("bp"),
            "hr": data.get("hr"),
            "spo2": data.get("spo2"),
            "temp": data.get("temp"),
            "rr": data.get("rr"),
        },
        None,
    )


def create_app(test_config=None):
    app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="")
    app_env = os.getenv("APP_ENV", "development").lower()
    app.config.from_mapping(
        APP_ENV=app_env,
        DATABASE_PATH=os.getenv(
            "TRIAGE_DATABASE_PATH", str(Path(__file__).with_name("triageai.db"))
        ),
        MAX_CONTENT_LENGTH=MAX_PHOTO_BYTES + 64 * 1024,
        CORS_ORIGINS=[
            origin.strip()
            for origin in os.getenv("TRIAGE_CORS_ORIGINS", "").split(",")
            if origin.strip()
        ],
    )
    if test_config:
        app.config.update(test_config)

    if app.config["CORS_ORIGINS"]:
        CORS(
            app,
            resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
            allow_headers=["Content-Type"],
        )

    app.teardown_appcontext(close_db)

    @app.errorhandler(413)
    def handle_request_too_large(exc):
        return error("Request body is too large.", 413)

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/login")
    def login_page():
        return redirect("/")

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "service": "TriageAI demo API",
                "warning": "Unauthenticated local demo; synthetic data only, not for clinical use.",
            }
        )

    @app.get("/api/patients")
    def patients():
        return list_patients()

    @app.get("/api/patients/<patient_id>/photo")
    def patient_photo(patient_id):
        photo = get_db().execute(
            "SELECT image_data,mime_type FROM patient_photos WHERE patient_id=?",
            (patient_id,),
        ).fetchone()
        if photo is None:
            return error("Patient photo not found.", 404)
        return Response(
            photo["image_data"],
            mimetype=photo["mime_type"],
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/patients/<patient_id>/photo")
    def update_patient_photo(patient_id):
        db = get_db()
        if not db.execute(
            "SELECT 1 FROM patients WHERE id=?", (patient_id,)
        ).fetchone():
            return error("Patient not found.", 404)

        upload = request.files.get("photo")
        if upload is None or not upload.filename:
            return error("Select a JPEG or PNG photo.")
        try:
            photo = process_patient_photo(upload)
        except ValueError as exc:
            return error(str(exc))

        try:
            save_patient_photo(db, patient_id, photo)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Database error while saving patient photo")
            return error("Could not save patient photo.", 500)
        return jsonify({"message": "Patient photo updated.", "patient_id": patient_id})

    @app.post("/api/patients")
    def create_patient():
        return register_patient()

    @app.post("/api/triage/assess")
    def assess():
        return assess_and_save()

    @app.post("/api/patients/<patient_id>/review")
    def review(patient_id):
        return record_review(patient_id)

    @app.get("/api/audit")
    def audit():
        return list_audit()

    with app.app_context():
        init_db()

    return app


def list_patients():
    rows = get_db().execute(
        """SELECT p.*, EXISTS(
        SELECT 1 FROM patient_photos ph WHERE ph.patient_id=p.id
        ) AS has_photo, a.priority, a.priority_label, a.reasons_json,
        a.missing_json, a.created_at AS assessed_at, r.status AS review_status
        FROM patients p
        LEFT JOIN assessments a ON a.id=(SELECT id FROM assessments WHERE patient_id=p.id ORDER BY id DESC LIMIT 1)
        LEFT JOIN reviews r ON r.id=(SELECT id FROM reviews WHERE patient_id=p.id ORDER BY id DESC LIMIT 1)
        ORDER BY p.created_at DESC"""
    ).fetchall()
    return jsonify({"patients": [dict(row) for row in rows]})


def register_patient():
    data = request_object()
    if data is None:
        return error("A JSON object is required.")
    patient, validation_error = validate_patient(data)
    if validation_error:
        return error(validation_error)
    try:
        photo = process_patient_photo(request.files.get("photo"))
    except ValueError as exc:
        return error(str(exc))

    db = get_db()
    try:
        db.execute(
            """INSERT INTO patients
            (id,name,age,sex,symptoms,duration,history,bp,hr,spo2,temp,rr,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                patient["patient_id"],
                patient["name"],
                patient["age"],
                patient["sex"],
                patient["symptoms"],
                patient["duration"],
                patient["history"],
                patient["bp"],
                patient["hr"],
                patient["spo2"],
                patient["temp"],
                patient["rr"],
                now(),
            ),
        )
        save_patient_photo(db, patient["patient_id"], photo)
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        return error("Patient ID already exists.", 409)
    return jsonify(
        {"message": "Patient registered", "patient_id": patient["patient_id"]}
    ), 201


def assess_and_save():
    data = request_object()
    if data is None:
        return error("A JSON object is required.")
    patient, validation_error = validate_patient(data)
    if validation_error:
        return error(validation_error)
    try:
        photo = process_patient_photo(request.files.get("photo"))
    except ValueError as exc:
        return error(str(exc))
    try:
        result = assess_patient(patient)
    except ValueError as exc:
        return error(str(exc))

    db = get_db()
    try:
        db.execute(
            """INSERT INTO patients
            (id,name,age,sex,symptoms,duration,history,bp,hr,spo2,temp,rr,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,age=excluded.age,sex=excluded.sex,
            symptoms=excluded.symptoms,duration=excluded.duration,history=excluded.history,
            bp=excluded.bp,hr=excluded.hr,spo2=excluded.spo2,temp=excluded.temp,rr=excluded.rr""",
            (
                patient["patient_id"],
                patient["name"],
                patient["age"],
                patient["sex"],
                patient["symptoms"],
                patient["duration"],
                patient["history"],
                patient["bp"],
                patient["hr"],
                patient["spo2"],
                patient["temp"],
                patient["rr"],
                now(),
            ),
        )
        save_patient_photo(db, patient["patient_id"], photo)
        cursor = db.execute(
            """INSERT INTO assessments
            (patient_id,priority,priority_label,reasons_json,missing_json,created_at)
            VALUES (?,?,?,?,?,?)""",
            (
                patient["patient_id"],
                result["priority"],
                result["priority_label"],
                result["reasons_json"],
                result["missing_json"],
                now(),
            ),
        )
        db.execute(
            """INSERT INTO audit_log
            (patient_id,event,details,actor,created_at) VALUES (?,?,?,?,?)""",
            (
                patient["patient_id"],
                "Assessment generated",
                result["priority"] + " suggestion; nurse review required",
                "TriageAI demo engine",
                now(),
            ),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Database error while saving assessment")
        return error("Could not save assessment.", 500)
    return (
        jsonify(
            {
                "assessment_id": cursor.lastrowid,
                "patient_id": patient["patient_id"],
                "priority": result["priority"],
                "priority_label": result["priority_label"],
                "reasons": result["reasons"],
                "missing": result["missing"],
                "review_required": True,
                "disclaimer": result["disclaimer"],
            }
        ),
        201,
    )


def record_review(patient_id):
    data = json_object()
    if data is None:
        return error("A JSON object is required.")
    status = data.get("status")
    if not isinstance(status, str) or status not in {
        "Confirmed",
        "Overridden",
        "Abstained",
    }:
        return error("Status must be Confirmed, Overridden or Abstained.")
    note = data.get("note", "")
    if not isinstance(note, str) or len(note) > 2000:
        return error("Review note must be a string of 2000 characters or fewer.")

    db = get_db()
    if not db.execute("SELECT id FROM patients WHERE id=?", (patient_id,)).fetchone():
        return error("Patient not found.", 404)
    try:
        db.execute(
            """INSERT INTO reviews (patient_id,status,note,actor,created_at)
            VALUES (?,?,?,?,?)""",
            (patient_id, status, note.strip(), DEMO_ACTOR, now()),
        )
        db.execute(
            """INSERT INTO audit_log (patient_id,event,details,actor,created_at)
            VALUES (?,?,?,?,?)""",
            (
                patient_id,
                status,
                note.strip() or "Demo user recorded " + status.lower(),
                DEMO_ACTOR,
                now(),
            ),
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Database error while recording review")
        return error("Could not save review.", 500)
    return jsonify({"message": "Review recorded", "patient_id": patient_id, "status": status})


def list_audit():
    rows = get_db().execute(
        "SELECT * FROM audit_log ORDER BY id DESC LIMIT 500"
    ).fetchall()
    return jsonify({"audit": [dict(row) for row in rows]})


if __name__ == "__main__":
    app = create_app()
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=app.config["APP_ENV"] == "development",
    )
