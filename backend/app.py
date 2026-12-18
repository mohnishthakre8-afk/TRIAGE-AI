from io import BytesIO
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import warnings
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import (
    Flask,
    Response,
    current_app,
    g,
    jsonify,
    redirect,
    request,
    send_from_directory,
    session,
)
from flask_cors import CORS
from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

if __package__:
    from .database import close_db, get_db, init_db
    from .triage_engine import assess_patient
else:
    from database import close_db, get_db, init_db
    from triage_engine import assess_patient

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
MAX_PHOTO_BYTES = 5 * 1024 * 1024
MAX_PHOTO_DIMENSION = 4096
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60
DEMO_EVALUATOR_EMAIL = "demo-evaluator@example.test"
DUMMY_PASSWORD_HASH = generate_password_hash("invalid-login-timing-placeholder")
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


def valid_csrf_token():
    expected = session.get("csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    return bool(
        expected
        and supplied
        and hmac.compare_digest(str(expected), supplied)
    )


def login_email_hash(email, remote_address):
    secret = str(current_app.secret_key).encode("utf-8")
    identity = f"{email}\0{remote_address}".encode("utf-8")
    return hmac.new(secret, identity, hashlib.sha256).hexdigest()


def login_is_limited(db, email_hash, current_time):
    row = db.execute(
        "SELECT attempt_count,window_started_at FROM auth_login_failures WHERE email_hash=?",
        (email_hash,),
    ).fetchone()
    return bool(
        row
        and current_time - row["window_started_at"] < LOGIN_FAILURE_WINDOW_SECONDS
        and row["attempt_count"] >= LOGIN_FAILURE_LIMIT
    )


def record_login_failure(db, email_hash, current_time):
    row = db.execute(
        "SELECT attempt_count,window_started_at FROM auth_login_failures WHERE email_hash=?",
        (email_hash,),
    ).fetchone()
    if row is None or current_time - row["window_started_at"] >= LOGIN_FAILURE_WINDOW_SECONDS:
        db.execute(
            """INSERT INTO auth_login_failures(email_hash,attempt_count,window_started_at)
            VALUES (?,1,?) ON CONFLICT(email_hash) DO UPDATE SET
            attempt_count=1,window_started_at=excluded.window_started_at""",
            (email_hash, current_time),
        )
    else:
        db.execute(
            "UPDATE auth_login_failures SET attempt_count=attempt_count+1 WHERE email_hash=?",
            (email_hash,),
        )
    db.commit()


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None
    return data


def request_object():
    if request.mimetype == "multipart/form-data":
        return request.form.to_dict()
    return json_object()


def parse_bool_setting(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"true", "1", "yes", "on"}:
        return True
    if normalized in {"false", "0", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be set to true or false.")


def seed_demo_database(db):
    db.execute(
        """INSERT INTO users(email,password_hash,role,is_active,created_at)
        VALUES (?,?,'nurse',1,?)""",
        (
            DEMO_EVALUATOR_EMAIL,
            generate_password_hash(secrets.token_urlsafe(48)),
            now(),
        ),
    )
    avatars = (
        make_synthetic_avatar((190, 132, 104), (52, 43, 41), (52, 103, 148), (219, 232, 247)),
        make_synthetic_avatar((125, 86, 66), (38, 34, 33), (133, 87, 118), (244, 224, 233)),
    )
    patients = (
        {
            "patient_id": "DEMO-001",
            "name": "Synthetic Example A",
            "age": 34,
            "sex": "Not specified",
            "symptoms": "Synthetic example of a mild headache",
            "duration": "2 hours",
            "history": "Synthetic evaluator scenario",
            "bp": "120/80",
            "hr": 82,
            "spo2": 98,
            "temp": 36.8,
            "rr": 16,
        },
        {
            "patient_id": "DEMO-002",
            "name": "Synthetic Example B",
            "age": 52,
            "sex": "Not specified",
            "symptoms": "Synthetic example of chest discomfort",
            "duration": "30 minutes",
            "history": "Synthetic evaluator scenario",
            "bp": "118/76",
            "hr": 88,
            "spo2": 97,
            "temp": 36.7,
            "rr": 17,
        },
    )
    for index, patient in enumerate(patients):
        assessment = assess_patient(patient)
        timestamp = now()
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
                timestamp,
            ),
        )
        db.execute(
            """INSERT INTO patient_photos(patient_id,image_data,mime_type,updated_at)
            VALUES (?,?,'image/png',?)""",
            (patient["patient_id"], avatars[index], timestamp),
        )
        db.execute(
            """INSERT INTO assessments
            (patient_id,priority,priority_label,reasons_json,missing_json,created_at)
            VALUES (?,?,?,?,?,?)""",
            (
                patient["patient_id"],
                assessment["priority"],
                assessment["priority_label"],
                assessment["reasons_json"],
                assessment["missing_json"],
                timestamp,
            ),
        )
        db.execute(
            """INSERT INTO audit_log
            (patient_id,event,details,actor,created_at)
            VALUES (?, 'Synthetic demo case created', ?, ?, ?)""",
            (
                patient["patient_id"],
                "Synthetic evaluator sample",
                DEMO_EVALUATOR_EMAIL,
                timestamp,
            ),
        )
    db.commit()


def make_synthetic_avatar(skin_color, hair_color, shirt_color, background_color):
    with Image.new("RGB", (96, 96), background_color) as image:
        draw = ImageDraw.Draw(image)
        draw.ellipse((10, 58, 86, 120), fill=shirt_color)
        draw.rectangle((39, 53, 57, 72), fill=skin_color)
        draw.ellipse((19, 7, 77, 70), fill=hair_color)
        draw.ellipse((27, 16, 69, 65), fill=skin_color)
        draw.ellipse((39, 37, 43, 41), fill=(42, 42, 42))
        draw.ellipse((53, 37, 57, 41), fill=(42, 42, 42))
        draw.arc((41, 40, 55, 53), start=15, end=165, fill=(90, 45, 45), width=2)
        output = BytesIO()
        image.save(output, format="PNG")
    return output.getvalue()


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
    secret_key = os.getenv("TRIAGE_SECRET_KEY")
    explicit_secret_key = bool(secret_key)
    explicit_database_path = bool(os.getenv("TRIAGE_DATABASE_PATH"))
    if not secret_key:
        if app_env in {"production", "prod"}:
            raise RuntimeError("TRIAGE_SECRET_KEY must be configured outside development.")
        secret_key = secrets.token_urlsafe(48)
    app.config.from_mapping(
        APP_ENV=app_env,
        DEMO_MODE=parse_bool_setting("DEMO_MODE"),
        SECRET_KEY=secret_key,
        DATABASE_PATH=os.getenv(
            "TRIAGE_DATABASE_PATH", str(Path(__file__).with_name("triageai.db"))
        ),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=app_env in {"production", "prod"},
        PERMANENT_SESSION_LIFETIME=8 * 60 * 60,
        TRUST_PROXY=os.getenv("TRIAGE_TRUST_PROXY") == "1",
        MAX_CONTENT_LENGTH=MAX_PHOTO_BYTES + 64 * 1024,
        CORS_ORIGINS=[
            origin.strip()
            for origin in os.getenv("TRIAGE_CORS_ORIGINS", "").split(",")
            if origin.strip()
        ],
    )
    if test_config:
        app.config.update(test_config)
        explicit_secret_key = explicit_secret_key or bool(test_config.get("SECRET_KEY"))
        explicit_database_path = explicit_database_path or bool(
            test_config.get("DATABASE_PATH")
        )

    production_mode = app.config["APP_ENV"] in {"production", "prod"}
    demo_mode = app.config["DEMO_MODE"]
    if production_mode and not explicit_secret_key:
        raise RuntimeError("TRIAGE_SECRET_KEY must be configured outside development.")
    if production_mode and len(str(app.config["SECRET_KEY"])) < 32:
        raise RuntimeError("TRIAGE_SECRET_KEY must contain at least 32 characters.")
    if production_mode and not explicit_database_path:
        raise RuntimeError(
            "Set TRIAGE_DATABASE_PATH to an isolated synthetic-data database before tunneling."
        )
    if demo_mode and not production_mode:
        raise RuntimeError("DEMO_MODE requires APP_ENV=production.")
    if demo_mode and not explicit_database_path:
        raise RuntimeError("DEMO_MODE requires an explicit isolated database path.")
    app.config["SESSION_COOKIE_SECURE"] = production_mode
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

    if app.config["CORS_ORIGINS"]:
        if "*" in app.config["CORS_ORIGINS"]:
            raise RuntimeError("Wildcard CORS origins are not allowed with session auth.")
        CORS(
            app,
            resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
            supports_credentials=True,
            allow_headers=["Content-Type", "X-CSRF-Token"],
        )

    app.teardown_appcontext(close_db)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.path.startswith("/api/") or request.path in {"/", "/login"}:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.before_request
    def require_authentication_and_csrf():
        if request.path in {
            "/login",
            "/api/health",
            "/api/auth/csrf",
            "/api/auth/login",
            "/api/auth/demo-status",
            "/api/auth/demo-login",
        } or request.endpoint == "static":
            return None

        user_id = session.get("user_id")
        if user_id is None:
            if request.path.startswith("/api/"):
                return error("Authentication required.", 401)
            return redirect("/login")

        user = get_db().execute(
            "SELECT id,email,role,is_active FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if user is None or not user["is_active"]:
            session.clear()
            if request.path.startswith("/api/"):
                return error("Authentication required.", 401)
            return redirect("/login")
        g.current_user = user

        method = request.method
        path = request.path
        write_roles = None
        if (method, path) in {
            ("POST", "/api/patients"),
            ("POST", "/api/triage/assess"),
        }:
            write_roles = {"admin", "nurse"}
        elif method == "POST" and re.fullmatch(
            r"/api/patients/[^/]+/(?:photo|review)", path
        ):
            write_roles = {"admin", "nurse"}
        elif method == "POST" and path == "/api/auth/logout":
            write_roles = {"admin", "doctor", "nurse"}

        if write_roles is not None and user["role"] not in write_roles:
            return error("This role does not have permission to make changes.", 403)
        if path.startswith("/api/") and method in {"POST", "PUT", "PATCH", "DELETE"}:
            if not valid_csrf_token():
                return error("A valid CSRF token is required.", 400)
        return None

    @app.errorhandler(413)
    def handle_request_too_large(_exc):
        return error("Request body is too large.", 413)

    @app.get("/")
    def index():
        return send_from_directory(FRONTEND_DIR, "index.html")

    @app.get("/login")
    def login_page():
        if session.get("user_id") is not None:
            return redirect("/")
        return send_from_directory(FRONTEND_DIR, "login.html")

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "service": "TriageAI demo API",
                "warning": "Authenticated prototype; synthetic data only, not for clinical use.",
            }
        )

    @app.get("/api/auth/csrf")
    def csrf_token():
        token = session.get("csrf_token")
        if token is None:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return jsonify({"csrf_token": token})

    @app.get("/api/auth/demo-status")
    def demo_status():
        return jsonify({"enabled": current_app.config["DEMO_MODE"]})

    @app.post("/api/auth/demo-login")
    def demo_login():
        if not current_app.config["DEMO_MODE"]:
            return error("Passwordless demo access is disabled.", 404)
        if not valid_csrf_token():
            return error("A valid CSRF token is required.", 400)
        user = get_db().execute(
            "SELECT id,email,role,is_active FROM users WHERE email=?",
            (DEMO_EVALUATOR_EMAIL,),
        ).fetchone()
        if user is None or not user["is_active"] or user["role"] != "nurse":
            current_app.logger.error("Demo evaluator account is unavailable.")
            return error("Demo evaluator access is unavailable.", 503)
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        return jsonify({"user": {"email": user["email"], "role": user["role"]}})

    @app.post("/api/auth/login")
    def login():
        if not valid_csrf_token():
            return error("A valid CSRF token is required.", 400)
        data = json_object()
        if data is None:
            return error("A JSON object is required.")
        email = data.get("email")
        password = data.get("password")
        if (
            not isinstance(email, str)
            or not isinstance(password, str)
            or not email.strip()
            or len(email) > 254
            or len(password) > 1024
        ):
            return error("Email and password are required.")

        normalized_email = email.strip().lower()
        email_hash = login_email_hash(normalized_email, request.remote_addr or "")
        current_time = int(time.time())
        db = get_db()
        if login_is_limited(db, email_hash, current_time):
            return error("Too many failed sign-in attempts. Try again in 15 minutes.", 429)

        user = db.execute(
            "SELECT id,email,password_hash,role,is_active FROM users WHERE email=?",
            (normalized_email,),
        ).fetchone()
        password_hash = user["password_hash"] if user is not None else DUMMY_PASSWORD_HASH
        password_matches = check_password_hash(password_hash, password)
        if user is None or not user["is_active"] or not password_matches:
            record_login_failure(db, email_hash, current_time)
            return error("Email or password is incorrect.", 401)

        db.execute("DELETE FROM auth_login_failures WHERE email_hash=?", (email_hash,))
        db.commit()
        session.clear()
        session.permanent = True
        session["user_id"] = user["id"]
        session["csrf_token"] = secrets.token_urlsafe(32)
        return jsonify(
            {
                "user": {
                    "email": user["email"],
                    "role": user["role"],
                }
            }
        )

    @app.get("/api/auth/me")
    def current_user():
        return jsonify(
            {
                "user": {
                    "email": g.current_user["email"],
                    "role": g.current_user["role"],
                }
            }
        )

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify({"message": "Signed out."})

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

    @app.cli.command("create-user")
    @click.option("--email", prompt=True)
    @click.option(
        "--role",
        type=click.Choice(["admin", "doctor", "nurse"], case_sensitive=False),
        prompt=True,
    )
    def create_user_command(email, role):
        normalized_email = email.strip().lower()
        if (
            not normalized_email
            or len(normalized_email) > 254
            or "@" not in normalized_email
            or any(character.isspace() for character in normalized_email)
        ):
            raise click.ClickException("Enter a valid email address.")
        password = click.prompt(
            "Password (12 characters minimum)", hide_input=True, confirmation_prompt=True
        )
        if len(password) < 12:
            raise click.ClickException("Password must contain at least 12 characters.")

        db = get_db()
        try:
            db.execute(
                """INSERT INTO users(email,password_hash,role,is_active,created_at)
                VALUES (?,?,?,?,?)""",
                (
                    normalized_email,
                    generate_password_hash(password),
                    role.lower(),
                    1,
                    now(),
                ),
            )
            db.commit()
        except sqlite3.IntegrityError as exc:
            db.rollback()
            raise click.ClickException("A user with that email already exists.") from exc
        click.echo(f"Created {role.lower()} account for {normalized_email}.")

    database_path = Path(app.config["DATABASE_PATH"])
    database_was_initialized = database_path.exists() and database_path.stat().st_size > 0
    if demo_mode and database_was_initialized:
        raise RuntimeError(
            "DEMO_MODE requires a fresh database so existing records cannot be exposed."
        )
    if production_mode and database_was_initialized:
        with closing(sqlite3.connect(database_path)) as existing_db:
            metadata_table = existing_db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_metadata'"
            ).fetchone()
            if metadata_table is None:
                raise RuntimeError(
                    "The tunnel database is not isolated. Choose a new synthetic-data database path."
                )
            marker = existing_db.execute(
                "SELECT value FROM app_metadata WHERE key='deployment_mode'"
            ).fetchone()
            if marker is None or marker[0] != "synthetic-demo":
                raise RuntimeError(
                    "The tunnel database is not marked as a synthetic demo database."
                )

    with app.app_context():
        init_db()
        if production_mode:
            db = get_db()
            db.execute(
                "INSERT OR IGNORE INTO app_metadata(key,value) VALUES ('deployment_mode','synthetic-demo')"
            )
            db.commit()
        if demo_mode:
            seed_demo_database(get_db())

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
            (patient_id, status, note.strip(), g.current_user["email"], now()),
        )
        db.execute(
            """INSERT INTO audit_log (patient_id,event,details,actor,created_at)
            VALUES (?,?,?,?,?)""",
            (
                patient_id,
                status,
                note.strip() or g.current_user["email"] + " recorded " + status.lower(),
                g.current_user["email"],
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
