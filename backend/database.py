import sqlite3
from pathlib import Path

from flask import current_app, g

DB_PATH = Path(__file__).with_name("triageai.db")

MIGRATIONS = {
    1: """
    CREATE TABLE IF NOT EXISTS patients(
      id TEXT PRIMARY KEY,name TEXT NOT NULL,age INTEGER NOT NULL,sex TEXT,
      symptoms TEXT NOT NULL,duration TEXT,history TEXT,bp TEXT,hr REAL,spo2 REAL,
      temp REAL,rr REAL,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS assessments(
      id INTEGER PRIMARY KEY AUTOINCREMENT,patient_id TEXT NOT NULL,priority TEXT NOT NULL,
      priority_label TEXT NOT NULL,reasons_json TEXT NOT NULL,missing_json TEXT NOT NULL,
      created_at TEXT NOT NULL,FOREIGN KEY(patient_id) REFERENCES patients(id));
    CREATE TABLE IF NOT EXISTS reviews(
      id INTEGER PRIMARY KEY AUTOINCREMENT,patient_id TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('Confirmed','Overridden','Abstained')),
      note TEXT,actor TEXT NOT NULL,created_at TEXT NOT NULL,
      FOREIGN KEY(patient_id) REFERENCES patients(id));
    CREATE TABLE IF NOT EXISTS audit_log(
      id INTEGER PRIMARY KEY AUTOINCREMENT,patient_id TEXT NOT NULL,event TEXT NOT NULL,
      details TEXT,actor TEXT NOT NULL,created_at TEXT NOT NULL,
      FOREIGN KEY(patient_id) REFERENCES patients(id));
    """,
    2: """
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      email TEXT NOT NULL COLLATE NOCASE UNIQUE,
      password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('admin','doctor','nurse')),
      is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
      created_at TEXT NOT NULL);
    """,
    3: """
    CREATE TABLE IF NOT EXISTS patient_photos(
      patient_id TEXT PRIMARY KEY,
      image_data BLOB NOT NULL,
      mime_type TEXT NOT NULL CHECK(mime_type IN ('image/jpeg','image/png')),
      updated_at TEXT NOT NULL,
      FOREIGN KEY(patient_id) REFERENCES patients(id) ON DELETE CASCADE);
    """,
    4: """
    CREATE TABLE IF NOT EXISTS auth_login_failures(
      email_hash TEXT PRIMARY KEY,
      attempt_count INTEGER NOT NULL,
      window_started_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS app_metadata(
      key TEXT PRIMARY KEY,
      value TEXT NOT NULL);
    """,
}


def get_db():
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(db_path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=5000")
        g.db = db
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    current_version = db.execute("PRAGMA user_version").fetchone()[0]
    latest_version = max(MIGRATIONS)
    if current_version > latest_version:
        raise RuntimeError(
            f"Database version {current_version} is newer than supported version {latest_version}."
        )

    for version in range(current_version + 1, latest_version + 1):
        script = (
            "BEGIN IMMEDIATE;\n"
            + MIGRATIONS[version]
            + f"\nPRAGMA user_version = {version};\nCOMMIT;"
        )
        try:
            db.executescript(script)
        except sqlite3.Error:
            if db.in_transaction:
                db.rollback()
            raise
