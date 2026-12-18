from io import BytesIO
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from backend.app import create_app
from backend.database import get_db


class LocalDemoTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "triage-test.db"
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE_PATH": str(self.database_path),
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_dashboard_and_api_work_without_sign_in(self):
        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b"TRIAGE AI workspace", dashboard.data)
        dashboard.close()

        old_login_url = self.client.get("/login")
        self.assertEqual(old_login_url.status_code, 302)
        self.assertEqual(old_login_url.location, "/")

        self.assertEqual(self.client.get("/api/patients").status_code, 200)
        self.assertEqual(self.client.get("/api/audit").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/csrf").status_code, 404)

    def test_assessment_and_review_need_no_credentials_or_csrf_token(self):
        assessment = self.client.post(
            "/api/triage/assess",
            json={
                "patient_id": "SYNTH001",
                "name": "Synthetic Example",
                "age": 35,
                "symptoms": "Example symptom",
            },
        )
        self.assertEqual(assessment.status_code, 201)

        review = self.client.post(
            "/api/patients/SYNTH001/review",
            json={"status": "Confirmed", "note": ""},
        )
        self.assertEqual(review.status_code, 200)

        with self.app.app_context():
            saved_review = get_db().execute(
                "SELECT actor FROM reviews WHERE patient_id='SYNTH001'"
            ).fetchone()
        self.assertEqual(saved_review["actor"], "Local demo user")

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
            }
        )
        with migrated_app.app_context():
            patient = get_db().execute(
                "SELECT name FROM patients WHERE id='SYNTH002'"
            ).fetchone()

        self.assertEqual(patient["name"], "Synthetic Patient")


if __name__ == "__main__":
    unittest.main()
