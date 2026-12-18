import sqlite3
from pathlib import Path
DB_PATH=Path(__file__).with_name("triageai.db")
def get_db():
    db=sqlite3.connect(DB_PATH); db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db
def init_db():
    db=get_db()
    db.executescript("""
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
    """)
    db.commit(); db.close()
