"""Local persistence for immutable snapshots and append-only journal records."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY, created TEXT NOT NULL, ticker TEXT NOT NULL,
                    request TEXT NOT NULL, snapshot TEXT
                );
                CREATE TABLE IF NOT EXISTS stages (
                    run_id INTEGER REFERENCES runs(id), role TEXT, result TEXT NOT NULL,
                    PRIMARY KEY (run_id, role)
                );
                CREATE TABLE IF NOT EXISTS journal (
                    id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id),
                    parent_id INTEGER REFERENCES journal(id), created TEXT NOT NULL,
                    entry TEXT NOT NULL
                );
            """)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("PRAGMA foreign_keys = ON")
                yield db
        finally:
            db.close()

    def create(self, request):
        with self.connection() as db:
            return db.execute("INSERT INTO runs(created,ticker,request) VALUES(?,?,?)",
                              (now(), request["ticker"], json.dumps(request))).lastrowid

    def save_snapshot(self, run_id, snapshot):
        with self.connection() as db:
            db.execute("UPDATE runs SET snapshot=? WHERE id=? AND snapshot IS NULL",
                       (json.dumps(snapshot), run_id))

    def save_stage(self, run_id, role, result):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO stages VALUES(?,?,?)",
                       (run_id, role, json.dumps(result)))

    def get(self, run_id):
        with self.connection() as db:
            run = dict(db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
            for field in ("request", "snapshot"):
                run[field] = json.loads(run[field]) if run[field] else None
            run["stages"] = {row["role"]: json.loads(row["result"]) for row in
                             db.execute("SELECT * FROM stages WHERE run_id=?", (run_id,))}
        return run

    def runs(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute(
                "SELECT id, created, ticker FROM runs ORDER BY id DESC")]

    def add_entry(self, run_id, entry, parent_id=None):
        with self.connection() as db:
            if parent_id is not None and not db.execute(
                "SELECT 1 FROM journal WHERE id=? AND run_id=? AND parent_id IS NULL",
                (parent_id, run_id),
            ).fetchone():
                raise ValueError("Follow-ups must reference a decision on the same run.")
            return db.execute(
                "INSERT INTO journal(run_id,parent_id,created,entry) VALUES(?,?,?,?)",
                (run_id, parent_id, now(), json.dumps(entry)),
            ).lastrowid

    def entries(self, ticker=""):
        with self.connection() as db:
            return [{**dict(row), "entry": json.loads(row["entry"])} for row in db.execute(
                """SELECT journal.*, runs.ticker FROM journal JOIN runs ON runs.id=run_id
                   WHERE (?='' OR runs.ticker=?) ORDER BY journal.id""", (ticker, ticker))]
