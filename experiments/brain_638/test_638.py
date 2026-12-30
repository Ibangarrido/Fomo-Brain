import base64, json, os, struct, tempfile, unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from joint_638 import freeze, scan, physical_tree, run, joint, Capacity, audit_concurrency
from legacy_638 import reserve_price, creation_receipt, historical_curve_fixture
from preflight import assess
from eur_plan import plan
class Physical(unittest.TestCase):
    def test_sparse_logical_counted(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir()
            with (p/"sparse").open("wb") as s:s.truncate(100000)
            self.assertEqual(physical_tree(p)["logical"],100000)
            with self.assertRaises(Capacity):scan(t,{"a":99999},200000)
    def test_allocated_small_files_overflow(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir()
            for i in range(10):(p/str(i)).write_bytes(b"x")
            d=physical_tree(p);self.assertGreater(d["allocated"],10)
            with self.assertRaises(Capacity):scan(t,{"a":10},1000000)
    def test_journal_and_temp_counted(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir()
            for n in ("sqlite","sqlite-journal","x.tmp"):(p/n).write_bytes(b"x"*100)
            self.assertEqual(physical_tree(p)["logical"],300)
    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir();(p/"bad").symlink_to("/tmp")
            with self.assertRaises(ValueError):scan(t,{"a":100000},100000)
    def test_hardlink_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir();(p/"a").write_bytes(b"a");os.link(p/"a",p/"b")
            with self.assertRaises(ValueError):physical_tree(p)
    def test_root_overhead_counts(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"a";p.mkdir()
            r=scan(t,{"a":100000},100000)
            self.assertEqual(r["total"]["allocated"],physical_tree(t)["allocated"])
            if r["total"]["allocated"]>0:
                with self.assertRaises(Capacity):scan(t,{"a":100000},r["total"]["allocated"]-1)
    def test_no_quota_or_live_claim(self):
        with tempfile.TemporaryDirectory() as t:
            r=assess(t);self.assertFalse(r["kernel_hard_quota_verified"]);self.assertFalse(r["gate_pass"])
class LegacyBridge(unittest.TestCase):
    def test_raw_units_6_8_9(self):
        for d in (6,8,9):
            self.assertAlmostEqual(float(reserve_price(30*10**d,"Q",d,1073*10**6,6)),30/1073)
    def test_missing_quote_fails_closed(self):
        for q in (None,"","unknown"):
            with self.assertRaises(ValueError):reserve_price(12,q,9,12,6)
    def test_invalid_decimals_and_bool(self):
        for d in (None,-1,19,True):
            with self.assertRaises(ValueError):reserve_price(12,"Q",d,12,6)
    def test_creation_explicit(self):
        e={"kind":"create","schema_tail":"exact_current_layout","quote_asset_status":"other_quote_mint","quote_mint":"Q","virtual_quote_reserves":30000000,"virtual_token_reserves":1000000,"mint":"M","signature":"S","source":"solana_finalized_logs"}
        r=creation_receipt(e,{"Q":6},6);self.assertEqual(r["price"],"30");self.assertFalse(r["entry_authorized"])
        with self.assertRaises(ValueError):creation_receipt(dict(e,schema_tail="legacy_or_truncated_tail"),{"Q":6},6)
    def test_curve_original_binary_layout(self):
        b=base64.b64encode(bytes(8)+struct.pack("<QQQQQ",1073000000000000,30000000000,793100000000000,0,1000000000000000)+bytes(33))
        r=historical_curve_fixture(b,"Q",9,6)
        self.assertAlmostEqual(float(r["price"]),30/1073000000);self.assertTrue(r["fixture_only"])
    def test_curve_non_sol_precision(self):
        for d in (6,8):
            b=base64.b64encode(bytes(8)+struct.pack("<QQQQQ",1073000000000000,30*10**d,0,0,1000000000000000)+bytes(33))
            r=historical_curve_fixture(b,"Q",d,6);self.assertAlmostEqual(float(r["price"]),30/1073000000)
class EUR(unittest.TestCase):
    def test_exact_120s_boundary(self):
        self.assertEqual(joint.parse_eur(joint.fixture_body(880),1000,1000,1120)["age_s"],"120")
    def test_121s_rejected(self):
        with self.assertRaises(ValueError):joint.parse_eur(joint.fixture_body(879),1000,1000,1000)
    def test_no_network_probe(self):
        with patch("urllib.request.build_opener",side_effect=AssertionError("network forbidden")):
            with self.assertRaises(PermissionError):joint.fetch_kraken_public(plan()["endpoint"])
        self.assertEqual(plan()["real_requests"],0)
class Concurrent(unittest.TestCase):
    def test_real_process_overlap_fixture(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"run"; r=run(p)
            a=json.loads((p/"metadata/concurrency.json").read_text())
            self.assertNotEqual(a["observer_pid"],a["exit_pid"])
            self.assertLessEqual(a["first_stop_persisted_ns"],a["observer_frame_end_ns"])
            self.assertLessEqual(a["observer_frame_end_ns"],a["exit_resumed_ns"])
            self.assertEqual(r["persisted_stops"],30)
            self.assertEqual(r["structural_routes"],26);self.assertEqual(r["eur"]["censored"],4)
            self.assertEqual(r["real_routes"],0);self.assertFalse(r["live_gate"]);self.assertIsNone(r["realized_eur"])
            self.assertFalse(a["kernel_hard_quota_verified"])
            self.assertTrue(audit_concurrency(p)["fixture_overlap"])
            # Same-size proof alteration: inherited size accounting alone cannot detect.
            a["exit_pid"]=a["observer_pid"]
            with (p/"metadata/concurrency.json").open("w") as out:json.dump(a,out)
            with self.assertRaises(ValueError):audit_concurrency(p)
if __name__=="__main__":unittest.main()
