"""Reconstruct the fixed shadow cohort from SQLite, never from optimistic summaries.
Interrupted sessions are censored permanently; no retries, new positions or market I/O.
"""
import json
import sqlite3
from pathlib import Path
from decimal import Decimal
from joint import readonly_exit
from paper_exit import PaperExit, TransactionalPaperExit, Position
from muse_cohort import key, read_freeze
from test_636 import MINT

def expected_position(i):
    return Position(key(i), MINT, 1000000+i, "0.00001", 1000+1000*i)

def reconstruct(path):
    path=Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("existing regular database required")
    f=read_freeze()
    ids=[key(i) for i in range(1,f["sample"]["count"]+1)]
    s=readonly_exit(path)
    try:
        positions={k for k, in s.db.execute("SELECT k FROM positions")}
        stops={k for k, in s.db.execute("SELECT k FROM stops")}
        receipts={k for k, in s.db.execute("SELECT DISTINCT k FROM receipts")}
        observations={k for k, in s.db.execute("SELECT DISTINCT k FROM observations")}
        if positions!=stops or positions-set(ids) or (receipts|observations)-positions:
            raise ValueError("orphaned or unexpected cohort records")
        rows=[]
        for i,k in enumerate(ids,1):
            if k not in positions:
                rows.append(dict(position=k,status="MISSING_POSITION",stop_ts=None,gap_detected=None,
                                 receipt_count=0,raw_units=None))
                continue
            p=s.position(k)
            if p!=expected_position(i):
                raise ValueError("position differs from fixed cohort")
            m=s._load(k)
            rs=s.audit_receipts(k)
            first=m.first_stop_ts
            if (first is not None and first!=p.entry_ts+20) or (first is None and rs):
                raise ValueError("stop timestamp or receipt mismatch")
            # The persisted observations must show exactly one initial stop if latched.
            log=[json.loads(b) for b, in s.db.execute("SELECT result FROM observations WHERE k=? ORDER BY id",(k,))]
            first_events=[r for r in log if r.get("new_stop_intent") is True]
            if len(first_events)!=int(first is not None) or any(r["first_stop_ts"]!=first for r in first_events):
                raise ValueError("stop observation identity mismatch")
            for r in rs:
                v=r["result"]
                if (r["source"]!="fixture_transport" or r["stop_ts"]!=first or
                    r["units_raw"]!=p.units_raw or r["input_mint"]!=p.mint or
                    v["status"] not in ("FIXTURE_QUOTE_STRUCTURAL","REJECTED") or
                    v["execution_verified"] is not False or v["protected"] is not False or
                    v["realized_eur"] is not None or v["net_eur"] is not None):
                    raise ValueError("invalid fixture receipt provenance or accounting")
            status=("NO_STOP" if first is None else "MISSING" if not rs else
                    "DUPLICATE" if len(rs)!=1 else rs[0]["result"]["status"])
            rows.append(dict(position=k,status=status,stop_ts=first,gap_detected=m.gap_detected,
                             receipt_count=len(rs),raw_units=p.units_raw))
        return dict(denominator=len(ids),positions=len(positions),
                    persisted_stops=sum(r["stop_ts"] is not None for r in rows),
                    receipts=sum(r["receipt_count"] for r in rows),
                    structural_routes=sum(r["status"]=="FIXTURE_QUOTE_STRUCTURAL" for r in rows),
                    real_routes=0,rows=rows)
    finally:s.close()

def validate_complete(root,summary):
    rebuilt=reconstruct(Path(root)/"exits/shadow.sqlite")
    cohort=json.loads((Path(root)/"exits/report.json").read_bytes())["cohort"]
    if rebuilt["positions"]!=30 or rebuilt["persisted_stops"]!=30:
        raise ValueError("incomplete cohort")
    for a,b in (("positions","positions"),("persisted_stops","persisted_stops"),
                ("receipts","receipts"),("fixture_structural","structural_routes"),("denominator","denominator")):
        if cohort[a]!=rebuilt[b]:raise ValueError("cohort aggregate differs from SQLite: "+a)
    for a,b in (("persisted_stops","persisted_stops"),("structural_routes","structural_routes"),
                ("cohort_denominator","denominator")):
        if summary[a]!=rebuilt[b]:raise ValueError("summary differs from SQLite: "+a)
    if len(cohort["rows"])!=len(rebuilt["rows"]):raise ValueError("wrong denominator")
    for a,b in zip(cohort["rows"],rebuilt["rows"]):
        for k in ("position","status","stop_ts","receipt_count","raw_units"):
            if a[k]!=b[k]:raise ValueError("row differs from SQLite: "+k)
        if a["gap_detected"] and not b["gap_detected"]:raise ValueError("gap erased")
    return rebuilt

def recover_interrupted(path):
    """Only on an exclusive, interrupted fixture session; never resume market monitoring.
    SQLite opens existing DB, recovers its journal and latches unknown gaps.
    """
    path=Path(path)
    if not path.is_file() or path.is_symlink() or any(Path(str(path)+suffix).is_symlink() for suffix in ("-journal","-wal","-shm")):
        raise ValueError("existing regular database and journal required")
    # Open existing database without creating one; allow SQLite to roll back a hot
    # journal before read-only reconstruction. This is exclusive offline recovery.
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=rw",uri=True)
    try:
        if db.execute("PRAGMA quick_check").fetchone()[0]!="ok":
            raise ValueError("corrupt interrupted database")
    finally:db.close()
    before=reconstruct(path)
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
        strict=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='quote_attempts'").fetchone() is not None
    db.close()
    s=(TransactionalPaperExit if strict else PaperExit)(path)
    try:
        if strict:
            for k,state in s.audit_attempts().items():
                if state=="PENDING":s.censor_interrupted(k)
            s.audit_attempts()
    finally:s.close()
    after=reconstruct(path)
    if any(r["gap_detected"] is not True for r in after["rows"] if r["raw_units"] is not None):
        raise ValueError("gap not latched")
    for a,b in zip(before["rows"],after["rows"]):
        if any(a[k]!=b[k] for k in ("position","status","stop_ts","receipt_count","raw_units")):
            raise ValueError("recovery changed financial evidence")
    return {**after,"status":"INTERRUPTED_CENSORED","entries":0,"euros":0,
            "realized_eur":None,"live_gate":False,"promotion":False}
