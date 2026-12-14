"""Read-only public market observation prototype. No trading or wallet access."""
import json
import sqlite3
import time
import urllib.request
import hashlib
import argparse

URL = "https://api.dexscreener.com/token-profiles/latest/v1"

def append(db, kind, payload, now):
    previous = db.execute("SELECT digest FROM events ORDER BY id DESC LIMIT 1").fetchone()
    prev = previous[0] if previous else ""
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(json.dumps([prev, now, kind, body]).encode()).hexdigest()
    with db:
        db.execute("INSERT INTO events(ts,kind,body,previous,digest) VALUES(?,?,?,?,?)",
                   (now, kind, body, prev, digest))

def poll(db):
    now = time.time()
    last = db.execute("SELECT MAX(ts) FROM events WHERE kind='heartbeat'").fetchone()[0]
    if last and now-last > 90:
        append(db, "gap", {"seconds": now-last}, now)
    try:
        req = urllib.request.Request(URL, headers={"User-Agent":"FomoBrain-PaperShadow/0.1"})
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.load(response)
        if not isinstance(data, list):
            raise ValueError("unexpected provider payload")
        tokens = [x for x in data if isinstance(x, dict) and x.get("chainId") == "solana"]
        append(db, "discovery", {"source":"dexscreener_profiles_not_births","tokens":tokens}, now)
        append(db, "heartbeat", {"ok":True,"count":len(tokens)}, now)
    except Exception as exc:
        append(db, "heartbeat", {"ok":False,"error":str(exc)}, now)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    with sqlite3.connect(args.db) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, body TEXT, previous TEXT, digest TEXT)")
        while True:
            start = time.monotonic()
            poll(db)
            if args.once:
                break
            time.sleep(max(0, 60-(time.monotonic()-start)))

if __name__ == "__main__":
    main()
