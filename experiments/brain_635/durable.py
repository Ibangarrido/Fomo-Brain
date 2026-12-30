"""Experimental, read-only durable evidence and synthetic PAPER stop intents."""
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from decimal import Decimal
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "brain_634"))
sys.path.insert(0, str(HERE.parent / "brain_634" / "exit_lab"))
from compact import canonical, digest, write_block, read_block
from stateful_exit import StopMonitor

def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)

def atomic(path, data):
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("xb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)
    sync_dir(path.parent)

class DurableArchive:
    """Commit sample blocks before publishing their manifest. No silent resume.
    A process interruption censors the session even if every committed block verifies.
    """
    def __init__(self, path, cap, receipts=1024, input_cap=2*1024**2):
        self.path = Path(path)
        self.manifest = self.path / "sample-manifest.json"
        if self.manifest.exists() or list(self.path.glob("sample-*.json.gz*")):
            raise FileExistsError("existing sample session; inspect, never overwrite")
        self.cap, self.limit, self.input_cap = cap, receipts, input_cap
        self.parts, self.rows = [], []
        self.pending = self.size = 0
        self.closed = False
        self._commit("open")

    def _body(self, status, parts=None):
        return canonical({"schema":1,"status":status,"parts":self.parts if parts is None else parts})

    def _commit(self, status):
        body = self._body(status)
        old = self.manifest.stat().st_size if self.manifest.exists() else 0
        if self.size + old + len(body) > self.cap:
            raise OverflowError("sample manifest cap")
        atomic(self.manifest, body)

    def write(self, kind, data):
        if self.closed or kind != "raw_frame":
            raise ValueError("archive closed or unexpected record")
        row = (data["source"], data["t"], data["frame"])
        n = len(canonical(row))
        if n > self.input_cap: raise OverflowError("oversized frame")
        if self.rows and (len(self.rows) >= self.limit or self.pending+n > self.input_cap
                          or data["sample"] != self.sample):
            self.flush()
        self.sample = data["sample"]
        self.rows.append(row); self.pending += n

    def flush(self):
        if not self.rows: return
        filename = f"sample-{len(self.parts):06}.json.gz"
        path = self.path / filename
        tmp = path.with_name(filename+".tmp")
        previous = self.parts[-1]["sha256"] if self.parts else "0"*64
        old = self.manifest.stat().st_size
        # reserve manifest double-write, including new entry, before the block write.
        reserve = old*2 + 2048
        if self.cap-self.size-reserve <= 0: raise OverflowError("archive full")
        part = write_block(tmp, self.rows, previous, self.cap-self.size-reserve)
        with tmp.open("rb") as f: os.fsync(f.fileno())
        part["file"] = filename
        proposed = self.parts + [part]
        if self.size+part["bytes"]+old+len(self._body("open",proposed)) > self.cap:
            raise OverflowError("archive full")
        os.replace(tmp,path); sync_dir(self.path)
        self.parts = proposed; self.size += part["bytes"]
        self._commit("open")
        self.rows.clear(); self.pending = 0

    def close(self):
        if self.closed: return
        self.flush(); self._commit("closed"); self.closed=True

    @staticmethod
    def inspect(path):
        path=Path(path)
        m=json.loads((path/"sample-manifest.json").read_bytes())
        expected={p["file"] for p in m["parts"]}
        actual={p.name for p in path.glob("sample-*.json.gz*")}
        prev="0"*64; count=0
        for p in m["parts"]:
            count+=len(read_block(path/p["file"],p,prev));prev=p["sha256"]
        uncommitted=sorted(actual-expected)
        return {"rows":count,"status":m["status"],"uncommitted":uncommitted,
                "complete":m["status"]=="closed" and expected==actual
                and not (path/"sample-manifest.json.tmp").exists()}

def snapshot(m):
    return dict(key=m.key, units=str(m.units), entry_price=str(m.entry_price),
                entry_ts=m.entry_ts, first_stop_ts=m.first_stop_ts,
                last_valid_ts=m.last_valid_ts,last_seen_now=m.last_seen_now,
                gap_detected=m.gap_detected,first_stop_snapshot=m.first_stop_snapshot)

def restore(d):
    m=StopMonitor(d["key"],Decimal(d["units"]),Decimal(d["entry_price"]),d["entry_ts"])
    for k in ("first_stop_ts","last_valid_ts","last_seen_now","gap_detected","first_stop_snapshot"):
        setattr(m,k,d[k])
    return m

class StopStore:
    """Independent SQLite file, no order interface. Explicit synthetic fixtures only.
    FULL synchronous rollback journal, atomic before returning an observation.
    """
    def __init__(self,path):
        self.db=sqlite3.connect(path, isolation_level=None,timeout=5)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS stops (k TEXT PRIMARY KEY, payload BLOB NOT NULL, sha TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS observations (id INTEGER PRIMARY KEY, k TEXT, result BLOB NOT NULL)")
        if self.db.execute("PRAGMA quick_check").fetchone()[0]!="ok":raise ValueError("corrupt stop store")
        # On every process open, existing fixtures have an unknown monitoring interval.
        # Mark them in one transaction before accepting observations.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            for (k,) in self.db.execute("SELECT k FROM stops").fetchall():
                m=self._load(k);m.gap_detected=True;self._save(m)
            self.db.commit()
        except BaseException:self.db.rollback();self.db.close();raise
    def _load(self,k):
        row=self.db.execute("SELECT payload,sha FROM stops WHERE k=?",(k,)).fetchone()
        if row is None:raise KeyError(k)
        if digest(row[0])!=row[1]:raise ValueError("stop state digest mismatch")
        d=json.loads(row[0])
        if d["key"]!=k:raise ValueError("identity mismatch")
        return restore(d)
    def _save(self,m):
        body=canonical(snapshot(m))
        self.db.execute("INSERT OR REPLACE INTO stops VALUES(?,?,?)",(m.key,body,digest(body)))
    def register_fixture(self,m):
        if not m.key.startswith("fixture:"):raise ValueError("only synthetic fixtures")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT 1 FROM stops WHERE k=?",(m.key,)).fetchone():raise ValueError("already registered")
            self._save(m); self.db.commit()
        except BaseException:self.db.rollback();raise
    def recover(self,k,now):
        # Restart cannot establish continuous monitoring; permanently latch gap.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            m=self._load(k);m.gap_detected=True
            r=m.observe(key=k, price=None, observed_ts=now,now=now,known_gap=True)
            self._save(m);self.db.execute("INSERT INTO observations(k,result) VALUES(?,?)",(k,canonical(r)))
            self.db.commit();return r
        except BaseException:self.db.rollback();raise
    def observe(self,k,**kwargs):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            m=self._load(k);r=m.observe(**kwargs)
            self._save(m);self.db.execute("INSERT INTO observations(k,result) VALUES(?,?)",(k,canonical(r)))
            self.db.commit();return r
        except BaseException:self.db.rollback();raise
    def close(self):self.db.close()
