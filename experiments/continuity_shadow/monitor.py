"""Read-only public market observation. No wallet access, trades or PAPER2 writes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time
import urllib.request

PROFILES = "https://api.dexscreener.com/token-profiles/latest/v1"
PAIRS = "https://api.dexscreener.com/token-pairs/v1/solana/"
INTERVAL = 15
DISCOVERY_INTERVAL = 60
GAP = 60

def open_db(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, body TEXT, previous TEXT, digest TEXT)")
    return db

def append(db, kind, payload, now):
    # Serialize chain updates even if an accidental second observer starts.
    db.execute("BEGIN IMMEDIATE")
    try:
        previous = db.execute("SELECT digest FROM events ORDER BY id DESC LIMIT 1").fetchone()
        prev = previous[0] if previous else ""
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(json.dumps([prev, now, kind, body]).encode()).hexdigest()
        db.execute("INSERT INTO events(ts,kind,body,previous,digest) VALUES(?,?,?,?,?)",
                   (now, kind, body, prev, digest))
        db.commit()
    except BaseException:
        db.rollback()
        raise

def request(url):
    req = urllib.request.Request(url, headers={"User-Agent":"FomoBrain-PaperShadow/0.2"})
    with urllib.request.urlopen(req, timeout=5) as response:
        payload = json.load(response)
    if not isinstance(payload, list):
        raise ValueError("unexpected provider payload")
    return payload

def positive(value):
    try:
        n = float(value)
        return not isinstance(value, bool) and math.isfinite(n) and n > 0
    except (ValueError, TypeError):
        return False

def read_active(snapshot):
    if snapshot is None:
        return None, []
    # Read a local copy only, never bootstrap or persist the PAPER2 book.
    state = json.loads(Path(snapshot).read_text(encoding="utf-8"))
    if state.get("portfolio_id") != "clean-v1-paper-2" or state.get("version") != 1:
        raise ValueError("not a PAPER2 snapshot")
    positions = state.get("positions")
    if not isinstance(positions, dict) or len(positions) > 3:
        raise ValueError("invalid active position set")
    keys = sorted(positions)
    for k in keys:
        parts = k.split(":")
        if len(parts) != 2 or not all(p.isascii() and p.isalnum() for p in parts):
            raise ValueError("invalid mint/pool")
    return state.get("last_run"), keys

def last_event(db, kind):
    row = db.execute("SELECT ts FROM events WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,)).fetchone()
    return row[0] if row else None

def poll(db, snapshot=None, fetch=request, clock=time.time):
    started = clock()
    last = last_event(db, "heartbeat")
    if last is not None and started-last > GAP:
        append(db, "process_gap", {"seconds":started-last}, started)
    active = []
    errors = []
    try:
        run, keys = read_active(snapshot)
        for key in keys:
            mint, pool = key.split(":")
            try:
                pairs = fetch(PAIRS + mint)
                matches = [p for p in pairs if isinstance(p, dict) and p.get("chainId") == "solana"
                           and p.get("pairAddress") == pool and (p.get("baseToken") or {}).get("address") == mint]
                row = matches[0] if len(matches) == 1 else {}
                price = row.get("priceUsd")
                liq = (row.get("liquidity") or {}).get("usd")
                valid = positive(price) and positive(liq)
                active.append({"key":key, "ok":valid, "price_usd":float(price) if valid else None,
                               "liquidity_usd":float(liq) if valid else None,
                               "provider_freshness_verified":False, "route_verified":False,
                               "retrieved_at":clock()})
            except Exception as exc:
                active.append({"key":key,"ok":False,"error":type(exc).__name__,"retrieved_at":clock()})
        append(db, "active_snapshot", {"source_run":run, "snapshot_supplied":snapshot is not None,
               "quotes":active, "note":"local snapshot may be stale; indicative only"}, clock())
    except Exception as exc:
        errors.append("snapshot:" + type(exc).__name__)
    last_discovery = last_event(db, "discovery_attempt")
    if last_discovery is None or started-last_discovery >= DISCOVERY_INTERVAL:
        try:
            tokens = [x for x in fetch(PROFILES) if isinstance(x,dict) and x.get("chainId")=="solana"]
            last_success = last_event(db, "discovery_success")
            finished = clock()
            if last_success is not None and finished-last_success > 2*DISCOVERY_INTERVAL:
                append(db, "discovery_success_gap", {"seconds":finished-last_success}, finished)
            append(db, "discovery_success", {"source":"dexscreener_profiles_not_births","tokens":tokens}, finished)
        except Exception as exc:
            errors.append("discovery:" + type(exc).__name__)
        append(db, "discovery_attempt", {"ok":not any(e.startswith("discovery:") for e in errors)}, clock())
    append(db, "heartbeat", {"errors":errors,"active_expected":len(active),
           "active_quoted":sum(x["ok"] for x in active),
           "duration_s":max(0,clock()-started)}, clock())

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--positions-file", help="Optional read-only PAPER2 snapshot COPY; manually refreshed")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    db_path = Path(args.db).resolve()
    if args.positions_file and db_path == Path(args.positions_file).resolve():
        parser.error("Database and read-only snapshot must be separate files")
    with open_db(db_path) as db:
        while True:
            start = time.monotonic()
            poll(db,args.positions_file)
            if args.once:
                break
            time.sleep(max(0,INTERVAL-(time.monotonic()-start)))

if __name__ == "__main__":
    main()
