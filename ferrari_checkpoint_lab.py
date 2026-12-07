"""Independent PAPER laboratory checkpoint journal; never imports live ledgers."""
import json
import sqlite3
from pathlib import Path

class CheckpointJournal:
    def __init__(self, directory):
        self.path = Path(directory) / "ferrari_experimental_checkpoints.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS checkpoints (seq INTEGER PRIMARY KEY, cycle TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)")
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        return db
    def save(self, cycle, state, expected_seq):
        if not isinstance(state, dict) or state.get("portfolio_id") != "ferrari-checkpoint-lab":
            raise ValueError("Experimental portfolio only")
        if not isinstance(cycle,str) or not cycle:
            raise ValueError("Cycle identity required")
        payload = json.dumps(state, sort_keys=True, allow_nan=False)
        from contextlib import closing
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT seq,payload FROM checkpoints WHERE cycle=?", (cycle,)).fetchone()
            if existing:
                if existing[1] != payload:
                    raise ValueError("Conflicting duplicate cycle")
                return existing[0]
            current = db.execute("SELECT COALESCE(MAX(seq),0) FROM checkpoints").fetchone()[0]
            if current != expected_seq:
                raise ValueError("Stale checkpoint writer")
            return db.execute("INSERT INTO checkpoints(cycle,payload) VALUES (?,?)",(cycle,payload)).lastrowid
    def latest(self):
        from contextlib import closing
        with closing(self.connect()) as db:
            row = db.execute("SELECT seq,payload FROM checkpoints ORDER BY seq DESC LIMIT 1").fetchone()
        return (row[0],json.loads(row[1])) if row else None
