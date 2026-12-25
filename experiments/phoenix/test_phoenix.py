import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import phoenix as p


def b58(data):
    n = int.from_bytes(data, "big")
    chars = ""
    while n:
        n, residue = divmod(n, 58)
        chars = p.BASE58[residue] + chars
    return "1" * (len(data)-len(data.lstrip(b"\x00"))) + chars


def birth(i=1, **overrides):
    mint = b58(i.to_bytes(32, "big"))
    sig = b58(i.to_bytes(64, "big"))
    return {"txType": "create", "mint": mint, "signature": sig, **overrides}


def record(row_id, source, connection, kind, at, mono=None, data=None, prev=""):
    payload = json.dumps(data or {}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    mono = at if mono is None else mono
    return {"id": row_id, "source": source, "connection": connection, "kind": kind,
            "at": at, "mono": mono, "data": payload, "previous": prev,
            "digest": p.event_digest(prev, at, mono, source, connection, kind, payload)}


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = p.Store(Path(self.temp.name) / "phoenix.sqlite")
        self.addCleanup(self.db.close)

    def test_only_free_birth_subscription(self):
        self.assertEqual(json.loads(p.SUBSCRIPTION), {"method": "subscribeNewToken"})
        self.assertTrue(all(u.startswith("wss://") and "?" not in u for u in p.SOURCES.values()))

    def test_valid_mint_signature_and_unknown_quote(self):
        result = p.birth_payload(birth(), 1000)
        self.assertIsNone(result["quote_mint"])
        self.assertIsNone(result["provider_timestamp"])
        self.assertIsNone(result["mayhem_mode"])
        self.assertEqual(result["mint"], birth()["mint"])

    def test_invalid_mint_signature(self):
        for key in ["mint", "signature"]:
            with self.assertRaises(ValueError):
                p.birth_payload(birth(**{key:"fake"}), 1000)

    def test_non_create_ignored(self):
        self.assertIsNone(p.birth_payload(birth(txType="buy"), 1000))
        self.assertIsNone(p.birth_payload({"message":"subscribed"}, 1000))

    def test_timestamp_and_non_sol_quote(self):
        quote = b58(bytes(range(32)))
        r = p.birth_payload(birth(quoteMint=quote, timestamp=1800000000000, isMayhemMode=True), 1800000001)
        self.assertEqual(r["quote_mint"], quote)
        self.assertEqual(r["provider_timestamp"], 1800000000)
        self.assertTrue(r["mayhem_mode"])
        self.assertIsNone(p.birth_payload(birth(timestamp=1800000200), 1800000001)["provider_timestamp"])

    def test_invalid_frames_recorded(self):
        p.handle_frame(self.db, "pumpdev", "c", "{bad")
        p.handle_frame(self.db, "pumpdev", "c", json.dumps(birth(mint="bad")))
        p.handle_frame(self.db, "pumpdev", "c", "x" * (p.MAX_FRAME + 1))
        self.assertEqual([r[0] for r in self.db.db.execute("SELECT kind FROM events")], ["invalid"] * 3)

    def test_ack_not_birth_and_dedup(self):
        p.handle_frame(self.db, "pumpdev", "c", '{"message":"subscribed"}')
        for _ in range(2):
            p.handle_frame(self.db, "pumpdev", "c", json.dumps(birth()))
        rows = self.db.db.execute("SELECT * FROM events").fetchall()
        start = min(r["at"] for r in rows) - 1
        result, _, _ = p.source_report(rows, start, start + 10)
        self.assertEqual(result["distinct_mints"], 1)
        self.assertEqual(result["duplicate_birth_frames"], 1)
        self.assertEqual(result["counts"]["control"], 1)

    def test_no_coverage_from_heartbeat_without_pong(self):
        rows = [record(1, "pumpdev", "c", "heartbeat", 10), record(2, "pumpdev", "c", "heartbeat", 20)]
        result, _, _ = p.source_report(rows, 0, 30)
        self.assertEqual(result["transport_coverage"], 0)

    def test_gaps_include_edges_and_restart(self):
        rows = [record(1, "pumpdev", "c1", "pong", 10), record(2, "pumpdev", "c1", "pong", 20),
                record(3, "pumpdev", "c2", "pong", 30), record(4, "pumpdev", "c2", "pong", 40)]
        r, _, _ = p.source_report(rows, 0, 60)
        self.assertEqual(r["covered_seconds"], 20)
        self.assertEqual(r["max_transport_blind_s"], 20)

    def test_no_bridge_after_disconnect(self):
        rows = [record(1, "pumpdev", "c", "pong", 10), record(2, "pumpdev", "c", "disconnect", 12),
                record(3, "pumpdev", "c", "pong", 20)]
        self.assertEqual(p.source_report(rows, 0, 30)[0]["covered_seconds"], 0)

    def test_no_bridge_overlong_and_clock_step(self):
        rows = [record(1, "pumpdev", "c", "pong", 10, 10),
                record(2, "pumpdev", "c", "pong", 50, 50),
                record(3, "pumpdev", "c", "pong", 60, 55)]
        r = p.source_report(rows, 0, 70)[0]
        self.assertEqual(r["covered_seconds"], 0)
        self.assertEqual(r["clock_faults"], 1)

    def test_union_and_conflict(self):
        b = p.birth_payload(birth(), 100)
        self.db.log("pumpdev", "c", "birth", b, at=10)
        self.db.log("pumpportal", "d", "birth", b, at=20)
        r = p.report(self.db, 0, 30)
        self.assertEqual((r["observed_union"], r["observed_intersection"]), (1, 1))
        self.db.log("pumpportal", "d", "birth", {**b, "signature": birth(2)["signature"]}, at=25)
        self.assertIn(b["mint"], p.report(self.db, 0, 30)["conflicting_mints"])

    def test_empty_window_cannot_pass(self):
        r = p.report(self.db, 0, 86400)
        self.assertFalse(r["phase0_pass"])
        self.assertEqual(r["observed_union"], 0)
        self.assertIsNone(r["sources"]["pumpdev"]["fraction_of_observed_union"])

    def test_short_window_cannot_pass(self):
        r = p.report(self.db, 0, 60)
        self.assertIn("window_under_24h", r["reasons"])

    def test_chain_tamper(self):
        self.db.log("pumpdev", "c", "pong", at=10)
        self.db.log("pumpdev", "c", "pong", at=20)
        self.assertTrue(p.report(self.db, 0, 30)["hash_chain_ok"])
        self.db.db.execute("UPDATE events SET data='{}x' WHERE id=1")
        self.db.db.commit()
        self.assertFalse(p.report(self.db, 0, 30)["hash_chain_ok"])

    def test_refuses_foreign_db(self):
        other = Path(self.temp.name) / "other" / "phoenix.sqlite"
        other.parent.mkdir()
        import sqlite3
        with sqlite3.connect(other) as conn:
            conn.execute("CREATE TABLE paper2(id INTEGER)")
        with self.assertRaises(ValueError):
            p.Store(other)

    def test_readonly_report_leaves_rows_unchanged(self):
        self.db.log("pumpdev", "c", "pong", at=10)
        reader = p.Store(self.db.path, readonly=True)
        try:
            self.assertTrue(p.report(reader, 0, 20)["hash_chain_ok"])
            with self.assertRaises(Exception):
                reader.log("pumpdev", "c", "pong", at=20)
        finally:
            reader.close()
        self.assertEqual(self.db.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)

    def test_full_synthetic_window_pass_and_silence_block(self):
        # Synthetic evidence only; no real continuity claimed.
        prev, count, records = "", 0, []
        for at in range(0, 86401, 10):
            for source in p.SOURCES:
                count += 1
                r = record(count, source, source, "pong", at, prev=prev)
                records.append(r); prev = r["digest"]
                if at % 120 == 0:
                    count += 1
                    b = p.birth_payload(birth(at + 1), at)
                    r = record(count, source, source, "birth", at, data=b, prev=prev)
                    records.append(r); prev = r["digest"]
        self.db.db.executemany("INSERT INTO events VALUES(:id,:at,:mono,:source,:connection,:kind,:data,:previous,:digest)", records)
        self.db.db.commit()
        result = p.report(self.db, 0, 86400)
        self.assertTrue(result["phase0_pass"])
        self.assertEqual(result["observed_union"], 721)
        self.assertTrue(result["hash_chain_ok"])
        # A transport with zero birth frames is not a passed source.
        rows = [r for r in records if r["source"] == "pumpdev" and r["kind"] == "pong"]
        r, _, _ = p.source_report(rows, 0, 86400)
        self.assertEqual(r["transport_coverage"], 1)
        self.assertEqual(r["max_birth_silence_s"], 86400)

    def test_transport_ping_records_pong(self):
        class FakeWS:
            async def ping(self):
                fut = asyncio.get_running_loop().create_future()
                fut.set_result(None)
                return fut
        async def run():
            task = asyncio.create_task(p.heartbeat(FakeWS(), self.db, "pumpdev", "x"))
            await asyncio.sleep(.01)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        asyncio.run(run())
        self.assertEqual(self.db.db.execute("SELECT kind FROM events").fetchone()[0], "pong")

    def test_pong_timeout_not_counted(self):
        class FakeWS:
            async def ping(self):
                return asyncio.get_running_loop().create_future()
        async def run():
            with patch.object(p, "PONG_TIMEOUT", .01):
                with self.assertRaises(TimeoutError):
                    await p.heartbeat(FakeWS(), self.db, "pumpdev", "x")
        asyncio.run(run())
        self.assertEqual(self.db.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
