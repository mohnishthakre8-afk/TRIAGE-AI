from io import BytesIO
from contextlib import closing
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.security import check_password_hash, generate_password_hash

from backend.app import create_app
from backend.database import get_db


class LocalDemoTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "triage-test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret-key-with-enough-entropy-123456",
                "DATABASE_PATH": str(self.database_path),
                "DEMO_MODE": False,
            }
        )
        self.client = self.app.test_client()
        self.add_user("admin@example.test", "admin", "test-password-123")
        login = self.login(self.client, "admin@example.test", "test-password-123")
        self.assertEqual(login.status_code, 200)
        self.csrf_token = self.client.get("/api/auth/csrf").get_json()["csrf_token"]

    def tearDown(self):
        self.temp_dir.cleanup()

    def add_user(self, email, role, password, is_active=1):
        with self.app.app_context():
            get_db().execute(
                """INSERT INTO users(email,password_hash,role,is_active,created_at)
                VALUES (?,?,?,?,?)""",
                (email, generate_password_hash(password), role, is_active, "2025-01-01"),
            )
            get_db().commit()

    def login(self, client, email, password):
        token = client.get("/api/auth/csrf").get_json()["csrf_token"]
        return client.post(
            "/api/auth/login",
            json={"email": email, "password": password},
            headers={"X-CSRF-Token": token},
        )

    @property
    def csrf_headers(self):
        return {"X-CSRF-Token": self.csrf_token}

    def test_authentication_and_csrf_protect_dashboard_and_api(self):
        anonymous = self.app.test_client()
        self.assertEqual(anonymous.get("/").status_code, 302)
        login_page = anonymous.get("/login")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn(b"Sign in", login_page.data)
        login_page.close()
        self.assertEqual(anonymous.get("/api/patients").status_code, 401)
        self.assertEqual(anonymous.get("/api/health").status_code, 200)
        self.assertFalse(anonymous.get("/api/auth/demo-status").get_json()["enabled"])
        demo_token = anonymous.get("/api/auth/csrf").get_json()["csrf_token"]
        self.assertEqual(
            anonymous.post(
                "/api/auth/demo-login",
                headers={"X-CSRF-Token": demo_token},
            ).status_code,
            404,
        )

        token = anonymous.get("/api/auth/csrf").get_json()["csrf_token"]
        bad_csrf = anonymous.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "test-password-123"},
        )
        self.assertEqual(bad_csrf.status_code, 400)
        bad_password = anonymous.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "incorrect-password"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(bad_password.status_code, 401)
        successful_login = self.login(
            anonymous, "admin@example.test", "test-password-123"
        )
        self.assertEqual(successful_login.status_code, 200)
        self.assertEqual(anonymous.get("/api/auth/me").get_json()["user"]["role"], "admin")
        token = anonymous.get("/api/auth/csrf").get_json()["csrf_token"]
        self.assertEqual(
            anonymous.post(
                "/api/auth/logout", headers={"X-CSRF-Token": token}
            ).status_code,
            200,
        )
        self.assertEqual(anonymous.get("/api/patients").status_code, 401)

        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"TRIAGE AI workspace", dashboard.data)
        dashboard.close()

        old_login_url = self.client.get("/login")
        self.assertEqual(old_login_url.status_code, 302)
        self.assertEqual(old_login_url.location, "/")

        self.assertEqual(self.client.get("/api/patients").status_code, 200)
        self.assertEqual(self.client.get("/api/audit").status_code, 200)

    def test_doctor_role_can_read_but_cannot_write(self):
        self.add_user("doctor@example.test", "doctor", "doctor-password-123")
        doctor = self.app.test_client()
        self.assertEqual(
            self.login(doctor, "doctor@example.test", "doctor-password-123").status_code,
            200,
        )
        token = doctor.get("/api/auth/csrf").get_json()["csrf_token"]
        self.assertEqual(doctor.get("/api/patients").status_code, 200)
        denied = doctor.post(
            "/api/triage/assess",
            json={
                "patient_id": "SYNTH007",
                "name": "Synthetic Example",
                "age": 35,
                "symptoms": "Example symptom",
            },
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(denied.status_code, 403)

    def test_failed_logins_are_rate_limited(self):
        anonymous = self.app.test_client()
        token = anonymous.get("/api/auth/csrf").get_json()["csrf_token"]
        responses = [
            anonymous.post(
                "/api/auth/login",
                json={"email": "admin@example.test", "password": "incorrect-password"},
                headers={"X-CSRF-Token": token},
            )
            for _ in range(5)
        ]
        self.assertTrue(all(response.status_code == 401 for response in responses))
        limited = anonymous.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "incorrect-password"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(limited.status_code, 429)
        other_client = self.app.test_client()
        other_token = other_client.get(
            "/api/auth/csrf",
            environ_base={"REMOTE_ADDR": "192.0.2.10"},
        ).get_json()["csrf_token"]
        other_address = other_client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "incorrect-password"},
            headers={"X-CSRF-Token": other_token},
            environ_base={"REMOTE_ADDR": "192.0.2.10"},
        )
        self.assertEqual(other_address.status_code, 401)

    def test_create_user_command_stores_a_password_hash(self):
        result = self.app.test_cli_runner().invoke(
            args=[
                "create-user",
                "--email",
                "nurse@example.test",
                "--role",
                "nurse",
            ],
            input="long-test-password-123\nlong-test-password-123\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        with self.app.app_context():
            user = get_db().execute(
                "SELECT password_hash,role FROM users WHERE email=?",
                ("nurse@example.test",),
            ).fetchone()
        self.assertEqual(user["role"], "nurse")
        self.assertNotEqual(user["password_hash"], "long-test-password-123")
        self.assertTrue(check_password_hash(user["password_hash"], "long-test-password-123"))

    def test_assessment_and_review_require_csrf_and_record_authenticated_actor(self):
        missing_csrf = self.client.post(
            "/api/triage/assess",
            json={"patient_id": "SYNTH001", "name": "Synthetic", "age": 35, "symptoms": "Example"},
        )
        self.assertEqual(missing_csrf.status_code, 400)
        assessment = self.client.post(
            "/api/triage/assess",
            json={
                "patient_id": "SYNTH001",
                "name": "Synthetic Example",
                "age": 35,
                "symptoms": "Example symptom",
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(assessment.status_code, 201)

        review = self.client.post(
            "/api/patients/SYNTH001/review",
            json={"status": "Confirmed", "note": ""},
            headers=self.csrf_headers,
        )
        self.assertEqual(review.status_code, 200)

        with self.app.app_context():
            saved_review = get_db().execute(
                "SELECT actor FROM reviews WHERE patient_id='SYNTH001'"
            ).fetchone()
        self.assertEqual(saved_review["actor"], "admin@example.test")

    def test_assessment_persists_valid_photo_and_exposes_photo_endpoint(self):
        image_bytes = BytesIO()
        image = Image.new("RGB", (4, 3), (40, 90, 150))
        image.save(image_bytes, format="PNG")
        image.close()
        image_bytes.seek(0)
        response = self.client.post(
            "/api/triage/assess",
            data={
                "patient_id": "SYNTH003",
                "name": "Synthetic Photo Example",
                "age": "28",
                "symptoms": "Example symptom",
                "photo": (image_bytes, "profile.png", "image/png"),
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 201)
        patients = self.client.get("/api/patients").get_json()["patients"]
        patient = next(row for row in patients if row["id"] == "SYNTH003")
        self.assertTrue(patient["has_photo"])

        photo = self.client.get("/api/patients/SYNTH003/photo")
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.mimetype, "image/png")
        self.assertEqual(photo.headers["Cache-Control"], "no-store")
        with Image.open(BytesIO(photo.data)) as saved_image:
            self.assertEqual(saved_image.size, (4, 3))

    def test_invalid_photo_is_rejected_without_creating_patient(self):
        response = self.client.post(
            "/api/triage/assess",
            data={
                "patient_id": "SYNTH004",
                "name": "Synthetic Invalid Photo",
                "age": "28",
                "symptoms": "Example symptom",
                "photo": (BytesIO(b"not an image"), "profile.png", "image/png"),
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("valid JPEG or PNG", response.get_json()["error"])
        self.assertEqual(self.client.get("/api/patients").get_json()["patients"], [])

    def test_jpeg_photo_is_reencoded_and_served_as_jpeg(self):
        image_bytes = BytesIO()
        image = Image.new("RGB", (4, 3), (40, 90, 150))
        image.save(image_bytes, format="JPEG")
        image.close()
        image_bytes.seek(0)
        response = self.client.post(
            "/api/triage/assess",
            data={
                "patient_id": "SYNTH005",
                "name": "Synthetic JPEG Example",
                "age": "28",
                "symptoms": "Example symptom",
                "photo": (image_bytes, "profile.jpg", "image/jpeg"),
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 201)
        photo = self.client.get("/api/patients/SYNTH005/photo")
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.mimetype, "image/jpeg")
        with Image.open(BytesIO(photo.data)) as saved_image:
            self.assertEqual(saved_image.format, "JPEG")

    def test_existing_patient_photo_can_be_added_or_replaced(self):
        created = self.client.post(
            "/api/patients",
            json={
                "patient_id": "SYNTH006",
                "name": "Synthetic Existing Patient",
                "age": 31,
                "symptoms": "Example symptom",
            },
            headers=self.csrf_headers,
        )
        self.assertEqual(created.status_code, 201)
        image_bytes = BytesIO()
        image = Image.new("RGB", (4, 3), (40, 90, 150))
        image.save(image_bytes, format="PNG")
        image.close()
        image_bytes.seek(0)
        response = self.client.post(
            "/api/patients/SYNTH006/photo",
            data={"photo": (image_bytes, "profile.png", "image/png")},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get("/api/patients/SYNTH006/photo").status_code, 200
        )

        replacement_bytes = BytesIO()
        replacement = Image.new("RGB", (4, 3), (150, 90, 40))
        replacement.save(replacement_bytes, format="JPEG")
        replacement.close()
        replacement_bytes.seek(0)
        response = self.client.post(
            "/api/patients/SYNTH006/photo",
            data={"photo": (replacement_bytes, "replacement.jpg", "image/jpeg")},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get("/api/patients/SYNTH006/photo").mimetype, "image/jpeg"
        )

    def test_existing_patient_data_survives_schema_migration(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        db = sqlite3.connect(legacy_path)
        with db:
            db.execute(
                """CREATE TABLE patients(
                id TEXT PRIMARY KEY,name TEXT NOT NULL,age INTEGER NOT NULL,sex TEXT,
                symptoms TEXT NOT NULL,duration TEXT,history TEXT,bp TEXT,hr REAL,spo2 REAL,
                temp REAL,rr REAL,created_at TEXT NOT NULL)"""
            )
            db.execute(
                """INSERT INTO patients
                (id,name,age,sex,symptoms,created_at)
                VALUES ('SYNTH002','Synthetic Patient',35,'Not specified','Example','2025-01-01')"""
            )
        db.close()

        migrated_app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": str(legacy_path),
                "DEMO_MODE": False,
            }
        )
        with migrated_app.app_context():
            patient = get_db().execute(
                "SELECT name FROM patients WHERE id='SYNTH002'"
            ).fetchone()

        self.assertEqual(patient["name"], "Synthetic Patient")

    def test_production_session_cookie_and_synthetic_database_guard(self):
        database_path = Path(self.temp_dir.name) / "tunnel-demo.db"
        config = {
            "TESTING": True,
            "APP_ENV": "production",
            "DEMO_MODE": False,
            "SECRET_KEY": "p" * 48,
            "DATABASE_PATH": str(database_path),
        }
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            production_app = create_app(config)
        with production_app.app_context():
            get_db().execute(
                """INSERT INTO users(email,password_hash,role,is_active,created_at)
                VALUES (?,?,?,?,?)""",
                (
                    "admin@example.test",
                    generate_password_hash("test-password-123"),
                    "admin",
                    1,
                    "2025-01-01",
                ),
            )
            get_db().commit()
        production_client = production_app.test_client()
        token = production_client.get("/api/auth/csrf").get_json()["csrf_token"]
        response = production_client.post(
            "/api/auth/login",
            json={"email": "admin@example.test", "password": "test-password-123"},
            headers={"X-CSRF-Token": token},
        )
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["Set-Cookie"]
        self.assertIn("Secure", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

        unmarked_path = Path(self.temp_dir.name) / "existing-local.db"
        with closing(sqlite3.connect(unmarked_path)) as db:
            db.execute("CREATE TABLE patients(id TEXT PRIMARY KEY)")
            db.commit()
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "not isolated"):
                create_app(
                    {
                        **config,
                        "DATABASE_PATH": str(unmarked_path),
                    }
                )

    def test_production_requires_explicit_secret_and_database_path(self):
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "TRIAGE_SECRET_KEY"):
                create_app(
                    {
                        "TESTING": True,
                        "APP_ENV": "production",
                        "DATABASE_PATH": str(
                            Path(self.temp_dir.name) / "no-secret.db"
                        ),
                    }
                )

            with self.assertRaisesRegex(RuntimeError, "TRIAGE_DATABASE_PATH"):
                create_app(
                    {
                        "TESTING": True,
                        "APP_ENV": "production",
                        "DEMO_MODE": False,
                        "SECRET_KEY": "p" * 48,
                    }
                )


class PasswordlessDemoModeTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "fresh-demo.db"
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "DEMO_MODE": "false",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            self.app = create_app(
                {
                    "TESTING": True,
                    "APP_ENV": "production",
                    "DEMO_MODE": True,
                    "SECRET_KEY": "d" * 48,
                    "DATABASE_PATH": str(self.database_path),
                }
            )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_passwordless_demo_can_register_synthetic_patient_and_upload_photo(self):
        login_page = self.client.get("/login")
        self.assertIn(b"Continue to Demo", login_page.data)
        login_page.close()
        self.assertTrue(self.client.get("/api/auth/demo-status").get_json()["enabled"])
        self.assertEqual(self.client.post("/api/auth/demo-login").status_code, 400)

        csrf = self.client.get("/api/auth/csrf").get_json()["csrf_token"]
        response = self.client.post(
            "/api/auth/demo-login",
            headers={"X-CSRF-Token": csrf},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["user"],
            {"email": "demo-evaluator@example.test", "role": "nurse"},
        )

        patient_rows = self.client.get("/api/patients").get_json()["patients"]
        self.assertEqual(len(patient_rows), 2)
        self.assertTrue(all(row["name"].startswith("Synthetic ") for row in patient_rows))
        self.assertTrue(all(row["has_photo"] for row in patient_rows))
        seeded_photo = self.client.get("/api/patients/DEMO-001/photo")
        self.assertEqual(seeded_photo.status_code, 200)
        self.assertEqual(seeded_photo.mimetype, "image/png")
        seeded_photo.close()

        token = self.client.get("/api/auth/csrf").get_json()["csrf_token"]
        headers = {"X-CSRF-Token": token}
        created = self.client.post(
            "/api/triage/assess",
            json={
                "patient_id": "DEMO-003",
                "name": "Synthetic Example C",
                "age": 30,
                "symptoms": "Synthetic intake test scenario",
            },
            headers=headers,
        )
        self.assertEqual(created.status_code, 201)

        image_bytes = BytesIO()
        image = Image.new("RGB", (4, 3), (40, 90, 150))
        image.save(image_bytes, format="PNG")
        image.close()
        image_bytes.seek(0)
        uploaded = self.client.post(
            "/api/patients/DEMO-003/photo",
            data={"photo": (image_bytes, "synthetic.png", "image/png")},
            headers=headers,
        )
        self.assertEqual(uploaded.status_code, 200)
        patient = next(
            row
            for row in self.client.get("/api/patients").get_json()["patients"]
            if row["id"] == "DEMO-003"
        )
        self.assertTrue(patient["has_photo"])
        self.assertEqual(
            self.client.get("/api/patients/DEMO-003/photo").mimetype,
            "image/png",
        )

    def test_demo_mode_refuses_to_reuse_any_existing_database(self):
        existing_path = Path(self.temp_dir.name) / "existing.db"
        with closing(sqlite3.connect(existing_path)) as db:
            db.execute("CREATE TABLE protected_records(value TEXT)")
            db.execute("INSERT INTO protected_records(value) VALUES ('keep-private')")
            db.commit()

        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "DEMO_MODE": "false",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "fresh database"):
                create_app(
                    {
                        "TESTING": True,
                        "APP_ENV": "production",
                        "DEMO_MODE": True,
                        "SECRET_KEY": "d" * 48,
                        "DATABASE_PATH": str(existing_path),
                    }
                )
        with closing(sqlite3.connect(existing_path)) as db:
            value = db.execute("SELECT value FROM protected_records").fetchone()[0]
        self.assertEqual(value, "keep-private")

    def test_demo_mode_requires_production_environment(self):
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "DEMO_MODE": "false",
                "TRIAGE_SECRET_KEY": "",
                "TRIAGE_DATABASE_PATH": "",
            },
        ):
            with self.assertRaisesRegex(RuntimeError, "APP_ENV=production"):
                create_app(
                    {
                        "TESTING": True,
                        "APP_ENV": "development",
                        "DEMO_MODE": True,
                        "SECRET_KEY": "d" * 48,
                        "DATABASE_PATH": str(
                            Path(self.temp_dir.name) / "not-created.db"
                        ),
                    }
                )


if __name__ == "__main__":
    unittest.main()
