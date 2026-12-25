"""Phoenix v0.1 — observation only; no wallet, trades, ledger or FOMO API."""
import argparse
import asyncio
from collections import Counter
import datetime as dt
import fcntl
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time
import uuid

SOURCES = {
    "pumpdev": "wss://pumpdev.io/ws",
    "pumpportal": "wss://pumpportal.fun/api/data",
}
SUBSCRIPTION = '{"method":"subscribeNewToken"}'  # the only outbound application message
PING_SECONDS = 10
PONG_TIMEOUT = 5
MAX_PONG_INTERVAL = 25
MAX_CLOCK_DRIFT = 2
MIN_WINDOW = 86400
MIN_COVERAGE = 0.95
MAX_BLIND = 300
MIN_BIRTHS = 20  # evidence floor; not proof of total-market discovery
MAX_FRAME = 65536
SCHEMA = "phoenix-observation-v0.1"
BASE58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def base58_size(value, size):
    if not isinstance(value, str) or not (1 <= len(value) <= 100):
        return False
    n = 0
    for char in value:
        if char not in BASE58:
            return False
        n = n * 58 + BASE58.index(char)
    zeros = len(value) - len(value.lstrip("1"))
    return zeros + (n.bit_length() + 7) // 8 == size


def birth_payload(msg, now):
    if not isinstance(msg, dict) or msg.get("txType") != "create":
        return None
    mint, signature = msg.get("mint"), msg.get("signature")
    if not base58_size(mint, 32) or not base58_size(signature, 64):
        raise ValueError("invalid_create_identity")
    quote = msg.get("quoteMint")
    t = msg.get("timestamp")
    if type(t) in (float, int) and math.isfinite(t):
        t = t / 1000 if t >= 1e12 else t
        # A timestamp outside the plausible window is unknown, never set to arrival.
        t = t if now - 86400 <= t <= now + 30 else None
    else:
        t = None
    mayhem = msg.get("isMayhemMode", msg.get("mayhemMode"))
    return {
        "mint": mint, "signature": signature,
        "quote_mint": quote if base58_size(quote, 32) else None,
        "provider_timestamp": t,
        "mayhem_mode": mayhem if type(mayhem) is bool else None,
    }


class Store:
    def __init__(self, path, *, readonly=False):
        self.path = Path(path).resolve()
        if self.path.name != "phoenix.sqlite":
            raise ValueError("use a dedicated fresh phoenix.sqlite, never an existing Brain ledger")
        if readonly and not self.path.is_file():
            raise FileNotFoundError(self.path)
        if not readonly:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(
            self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rwc"),
            uri=True, timeout=5,
        )
        self.db.row_factory = sqlite3.Row
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables and not readonly:
            self.db.executescript("""
                CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE events (id INTEGER PRIMARY KEY, at REAL NOT NULL, mono REAL NOT NULL,
                    source TEXT NOT NULL, connection TEXT NOT NULL, kind TEXT NOT NULL,
                    data TEXT NOT NULL, previous TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE INDEX event_time ON events(at);
            """)
            self.db.execute("INSERT INTO meta VALUES('schema',?)", (SCHEMA,))
            self.db.commit()
        elif tables != {"meta", "events"}:
            self.db.close()
            raise ValueError("refusing non-Phoenix database")
        marker = self.db.execute("SELECT value FROM meta WHERE name='schema'").fetchone()
        if not marker or marker[0] != SCHEMA:
            self.db.close()
            raise ValueError("wrong schema")
        if not readonly:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")

    def log(self, source, connection, kind, data=None, *, at=None, mono=None):
        at = time.time() if at is None else at
        mono = time.monotonic() if mono is None else mono
        payload = json.dumps(data or {}, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT digest FROM events ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else ""
            digest = event_digest(prev, at, mono, source, connection, kind, payload)
            self.db.execute("INSERT INTO events(at,mono,source,connection,kind,data,previous,digest) VALUES(?,?,?,?,?,?,?,?)",
                            (at, mono, source, connection, kind, payload, prev, digest))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def close(self):
        self.db.close()


def event_digest(prev, at, mono, source, connection, kind, payload):
    fields = [prev, float(at), float(mono), source, connection, kind, payload]
    return hashlib.sha256(json.dumps(fields, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def verify_chain(rows):
    prev = ""
    last_id = None
    for row in rows:
        digest = event_digest(prev, row["at"], row["mono"], row["source"], row["connection"], row["kind"], row["data"])
        if (row["previous"] != prev or row["digest"] != digest or
                (last_id is not None and row["id"] != last_id + 1)):
            return False
        prev = row["digest"]
        last_id = row["id"]
    return True


def handle_frame(store, source, connection, frame):
    at, mono = time.time(), time.monotonic()
    raw = frame.encode() if isinstance(frame, str) else bytes(frame)
    if len(raw) > MAX_FRAME:
        store.log(source, connection, "invalid", {"reason": "frame_too_large"}, at=at, mono=mono)
        return
    try:
        msg = json.loads(raw)
        b = birth_payload(msg, at)
    except (ValueError, TypeError, UnicodeError, OverflowError) as e:
        store.log(source, connection, "invalid", {"reason": type(e).__name__, "sha256": hashlib.sha256(raw).hexdigest()}, at=at, mono=mono)
        return
    if b is None:
        # Count provider messages without treating an ACK/error as a birth or freshness.
        store.log(source, connection, "control", {"sha256": hashlib.sha256(raw).hexdigest()}, at=at, mono=mono)
    else:
        store.log(source, connection, "birth", {**b, "frame_sha256": hashlib.sha256(raw).hexdigest()}, at=at, mono=mono)


async def receive(ws, store, source, connection):
    async for frame in ws:
        handle_frame(store, source, connection, frame)
    raise ConnectionError("feed_closed")


async def heartbeat(ws, store, source, connection):
    while True:
        t0 = time.monotonic()
        pong_waiter = await ws.ping()
        await asyncio.wait_for(pong_waiter, timeout=PONG_TIMEOUT)
        store.log(source, connection, "pong", {"rtt_s": round(time.monotonic() - t0, 6)})
        await asyncio.sleep(PING_SECONDS)


async def watch_source(source, store, *, connect=None):
    if connect is None:
        from websockets.asyncio.client import connect
    delay = 5
    while True:
        connection = uuid.uuid4().hex
        store.log(source, connection, "connecting")
        jobs = []
        start = time.monotonic()
        try:
            # There is at most one connection per provider in this process.
            # No API key, no funded accounts, no trade subscriptions, no custom URL.
            async with connect(SOURCES[source], open_timeout=10, close_timeout=3,
                               ping_interval=None, max_size=MAX_FRAME, max_queue=64) as ws:
                store.log(source, connection, "connected")
                await ws.send(SUBSCRIPTION)
                store.log(source, connection, "subscription_sent")
                jobs = [asyncio.create_task(receive(ws, store, source, connection)),
                        asyncio.create_task(heartbeat(ws, store, source, connection))]
                try:
                    done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
                    for job in done:
                        job.result()
                    raise ConnectionError("stream_task_stopped")
                finally:
                    for job in jobs:
                        job.cancel()
                    await asyncio.gather(*jobs, return_exceptions=True)
        except asyncio.CancelledError:
            store.log(source, connection, "disconnect", {"reason": "session_end"})
            raise
        except (OSError, TimeoutError, ConnectionError) as e:
            store.log(source, connection, "disconnect", {"reason": type(e).__name__})
        except Exception as e:
            # Failure to persist evidence is fatal; don't continue unobserved.
            if isinstance(e, sqlite3.Error):
                raise
            status = getattr(getattr(e, "response", None), "status_code", None)
            details = {"reason": type(e).__name__}
            if type(status) is int:
                details["http_status"] = status
            store.log(source, connection, "disconnect", details)
        if time.monotonic() - start >= 60:
            delay = 5
        store.log(source, connection, "retry_wait", {"seconds": delay})
        await asyncio.sleep(delay)
        delay = min(delay * 2, 60)


async def run(store, seconds):
    session = uuid.uuid4().hex
    store.log("system", session, "run_start", {"duration_requested_s": seconds})
    jobs = [asyncio.create_task(watch_source(source, store)) for source in SOURCES]
    timer = asyncio.create_task(asyncio.sleep(seconds))
    try:
        done, _ = await asyncio.wait([timer, *jobs], return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            job.result()
        if timer not in done:
            raise RuntimeError("collector_stopped_early")
    finally:
        for job in [timer, *jobs]:
            job.cancel()
        await asyncio.gather(timer, *jobs, return_exceptions=True)
        store.log("system", session, "run_end")


def interval_stats(intervals, start, end):
    merged = []
    for left, right in sorted(intervals):
        left, right = max(start, left), min(end, right)
        if right <= left:
            continue
        if merged and left <= merged[-1][1]:
            merged[-1][1] = max(right, merged[-1][1])
        else:
            merged.append([left, right])
    cursor, gaps = start, []
    for left, right in merged:
        if left > cursor:
            gaps.append(left - cursor)
        cursor = right
    if end > cursor:
        gaps.append(end - cursor)
    covered = sum(r - l for l, r in merged)
    return covered, max(gaps, default=0.0)


def source_report(rows, start, end):
    last_pong, intervals = {}, []
    kinds = Counter()
    birth_times, mints, identities = [], set(), set()
    signatures = {}
    unknown_quote = unknown_timestamp = 0
    clock_faults = 0
    for row in rows:
        kind, connection = row["kind"], row["connection"]
        kinds[kind] += 1
        if kind in ("connecting", "disconnect"):
            last_pong.pop(connection, None)
        if kind == "pong":
            at, mono = row["at"], row["mono"]
            if connection in last_pong:
                prev_at, prev_mono = last_pong[connection]
                delta = at - prev_at
                mono_delta = mono - prev_mono
                if delta <= 0 or mono_delta <= 0 or abs(delta - mono_delta) > MAX_CLOCK_DRIFT:
                    clock_faults += 1
                elif delta <= MAX_PONG_INTERVAL and mono_delta <= MAX_PONG_INTERVAL:
                    intervals.append((prev_at, at))
            last_pong[connection] = (at, mono)
        if kind == "birth":
            b = json.loads(row["data"])
            ident = (b["mint"], b["signature"])
            if ident in identities:
                continue
            identities.add(ident)
            signatures.setdefault(b["mint"], set()).add(b["signature"])
            mints.add(b["mint"])
            birth_times.append(row["at"])
            unknown_quote += b["quote_mint"] is None
            unknown_timestamp += b["provider_timestamp"] is None
    covered, largest_gap = interval_stats(intervals, start, end)
    times = [start, *sorted(birth_times), end]
    return {
        "covered_seconds": round(covered, 3),
        "transport_coverage": covered / (end - start),
        "max_transport_blind_s": largest_gap,
        "max_birth_silence_s": max((b-a for a,b in zip(times,times[1:])), default=end-start),
        "distinct_mints": len(mints),
        "unique_birth_identities": len(identities),
        "duplicate_birth_frames": kinds["birth"] - len(identities),
        "conflicting_mints": sorted(m for m, txs in signatures.items() if len(txs) > 1),
        "unknown_quote": unknown_quote, "unknown_provider_timestamp": unknown_timestamp,
        "clock_faults": clock_faults, "counts": dict(kinds),
    }, mints, signatures


def report(store, start, end):
    if not (math.isfinite(start) and math.isfinite(end) and start < end):
        raise ValueError("invalid window")
    rows = store.db.execute("SELECT * FROM events ORDER BY id").fetchall()
    chain_ok = verify_chain(rows)
    in_window = [r for r in rows if start <= r["at"] <= end]
    # Audit all source events in the selected window; never cherry-pick sessions.
    sources, sets, sigs = {}, [], {}
    for source in SOURCES:
        results, mints, signatures = source_report([r for r in in_window if r["source"] == source], start, end)
        sources[source] = results
        sets.append(mints)
        for mint, txs in signatures.items():
            sigs.setdefault(mint, set()).update(txs)
    union = set.union(*sets)
    both = set.intersection(*sets)
    conflicts = sorted(m for m, txs in sigs.items() if len(txs) > 1)
    for result, mints in zip(sources.values(), sets):
        result["fraction_of_observed_union"] = len(mints) / len(union) if union else None
    reasons = []
    if end - start < MIN_WINDOW:
        reasons.append("window_under_24h")
    if not chain_ok:
        reasons.append("evidence_hash_chain_invalid")
    if conflicts:
        reasons.append("conflicting_creation_identity")
    for source, result in sources.items():
        if result["transport_coverage"] < MIN_COVERAGE:
            reasons.append(source + ":coverage_under_95pct")
        if result["max_transport_blind_s"] > MAX_BLIND:
            reasons.append(source + ":transport_gap_over_5min")
        if result["max_birth_silence_s"] > MAX_BLIND or result["distinct_mints"] < MIN_BIRTHS:
            reasons.append(source + ":insufficient_birth_feed_evidence")
        if result["clock_faults"]:
            reasons.append(source + ":clock_discontinuity")
    return {"mode": "OBSERVATION_ONLY", "window_start": start, "window_end": end,
            "window_seconds": end-start, "sources": sources, "observed_union": len(union),
            "observed_intersection": len(both), "conflicting_mints": conflicts,
            "hash_chain_ok": chain_ok, "head_digest": rows[-1]["digest"] if rows else None,
            "phase0_pass": not reasons, "not_proven": ["all_market_births", "early_quotes", "protection", "profitability"],
            "reasons": reasons}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="dedicated data directory/phoenix.sqlite")
    sub = parser.add_subparsers(dest="command", required=True)
    collector = sub.add_parser("collect")
    collector.add_argument("--seconds", type=int, default=86400)
    reporter = sub.add_parser("report")
    reporter.add_argument("--start", help="ISO-8601 with timezone (default first recorded start)")
    reporter.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    store = Store(args.db, readonly=args.command == "report")
    try:
        if args.command == "collect":
            if not (1 <= args.seconds <= 86400):
                parser.error("--seconds must be 1..86400")
            # Deliberately bounded; operator must decide external host and launch.
            lock_path = store.path.with_suffix(".sqlite.lock")
            with lock_path.open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    parser.error("another Phoenix collector already uses this database")
                asyncio.run(run(store, args.seconds))
        else:
            if args.start:
                parsed = dt.datetime.fromisoformat(args.start.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parser.error("--start requires timezone")
                start = parsed.timestamp()
            else:
                start = store.db.execute("SELECT MIN(at) FROM events WHERE kind='run_start'").fetchone()[0]
                if start is None:
                    parser.error("no collection started")
            if not (0 < args.hours <= 24):
                parser.error("--hours must be in (0,24]")
            end = min(start + args.hours*3600, time.time())
            print(json.dumps(report(store, start, end), ensure_ascii=False, indent=2, allow_nan=False))
    finally:
        store.close()


if __name__ == "__main__":
    main()
