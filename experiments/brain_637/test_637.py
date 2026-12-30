import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from joint import (Budget, Capacity, bytes_tree, convert_receipt, fetch_kraken_public,
                   fixture_body, freeze, parse_eur, run, audit_joint, SOL)

def receipt(status="FIXTURE_QUOTE_STRUCTURAL", mint=SOL):
    return {"position":"fixture:test","received":1000,"output_mint":mint,
            "source":"fixture_transport","result":{"status":status,"out_lamports":80000000,
                                                    "minimum_lamports":78400000}}

class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"session"
        self.b=Budget(self.root)
    def test_exact_frozen_limits(self):
        f=freeze()
        self.assertEqual(sum(f["allocations"].values()),22369621)
        self.assertLessEqual(f["hour_bytes"]*24,536870912)
        self.assertFalse(f["live_authorized"])
    def test_subcap_no_borrow(self):
        with self.assertRaises(Capacity):
            self.b.check({"observer":17000001})
        self.assertLess(sum(self.b.usage().values()),self.b.f["hour_bytes"])
    def test_rollbacks_and_temp_counted(self):
        path=self.root/"exits";path.mkdir()
        (path/"db").write_bytes(b"a"*100)
        (path/"db-journal").write_bytes(b"a"*200)
        (path/"orphan.tmp").write_bytes(b"a"*300)
        self.assertEqual(self.b.usage()["exits"],600)
    def test_unknown_root_file_rejected(self):
        (self.root/"hidden").write_bytes(b"a")
        with self.assertRaises(ValueError):self.b.check()
    def test_symlink_rejected(self):
        (self.root/"eur"/"alias").symlink_to(self.root/"metadata"/"session.json")
        with self.assertRaises(ValueError):self.b.check()
    def test_oversized_write_no_partial(self):
        with self.assertRaises(Capacity):self.b.write("eur","large.json",{"x":"x"*1500001})
        self.assertFalse((self.root/"eur"/"large.json").exists())
    def test_no_reuse(self):
        with self.assertRaises(FileExistsError):Budget(self.root)
    def test_existing_overflow_not_reclassified(self):
        (self.root/"eur"/"oversized").write_bytes(b"x"*1500001)
        with self.assertRaises(Capacity):self.b.check()

class EURTests(unittest.TestCase):
    def test_exact_decimal_gross_and_minimum_no_profit(self):
        r=convert_receipt(receipt(),lambda url:fixture_body(999),lambda:1000)
        self.assertEqual(r["status"],"FIXTURE_EUR_INDICATIVE")
        self.assertEqual(r["gross_indicative_eur"],"8.00")
        self.assertEqual(r["minimum_indicative_eur"],"7.84")
        self.assertIsNone(r["net_eur"]);self.assertIsNone(r["realized_eur"])
        self.assertFalse(r["execution_verified"])
        self.assertTrue(r["body_sha256"])
    def test_stale(self):
        with self.assertRaises(ValueError):parse_eur(fixture_body(879),1000,1000,1000)
    def test_future_trade_not_backfilled(self):
        with self.assertRaises(ValueError):parse_eur(fixture_body(1001),1000,1000,1002)
    def test_wrong_pair(self):
        with self.assertRaises(ValueError):parse_eur(fixture_body(999,pair="SOLUSD"),1000,1000,1000)
    def test_unknown_and_bad_prices(self):
        for x in ("NaN","Infinity","0","-1",True):
            with self.subTest(x=x),self.assertRaises(ValueError):
                parse_eur(fixture_body(999,price=x),1000,1000,1000)
    def test_429_no_retry_or_fallback(self):
        calls=[]
        def transport(url):
            calls.append(url)
            raise HTTPError(url,429,"rate",{},None)
        r=convert_receipt(receipt(),transport,lambda:1000)
        self.assertEqual(r["reason"],"HTTP_429")
        self.assertEqual(len(calls),1)
        self.assertIsNone(r["gross_indicative_eur"])
    def test_no_route_no_fx_call(self):
        r=convert_receipt(receipt("REJECTED"),lambda url:self.fail("unexpected request"),lambda:1000)
        self.assertEqual(r["status"],"CENSORED")
    def test_wrong_asset_never_sol(self):
        r=convert_receipt(receipt(mint="USDC"),lambda url:self.fail("unexpected request"),lambda:1000)
        self.assertEqual(r["status"],"CENSORED")
    def test_slow_receipt(self):
        with self.assertRaises(ValueError):parse_eur(fixture_body(999),1000,1000,1121)
    def test_duplicate_json_key(self):
        with self.assertRaises(ValueError):
            parse_eur(b'{"error":[],"error":[],"result":{}}',1000,1000,1000)
    def test_body_bound(self):
        with self.assertRaises(ValueError):parse_eur(b"x"*32769,1000,1000,1000)
    def test_direct_transport_disabled(self):
        with patch("urllib.request.build_opener",side_effect=AssertionError("network forbidden")):
            with self.assertRaises(PermissionError):fetch_kraken_public(freeze()["eur"]["url"])
    def test_no_transport(self):
        with self.assertRaises(PermissionError):convert_receipt(receipt(),None,lambda:1000)

class Integration(unittest.TestCase):
    def test_joint_actual_bytes_and_denominator(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"joint"
            r=run(p)
            self.assertEqual(r["total_bytes"],bytes_tree(p))
            self.assertEqual(r["projected_24h_bytes"],24*bytes_tree(p))
            self.assertEqual(r["cohort_denominator"],30)
            self.assertEqual(r["persisted_stops"],30)
            self.assertEqual(r["structural_routes"],26)
            self.assertEqual(r["eur"],{"converted_fixture":26,"censored":4})
            self.assertEqual(r["real_routes"],0)
            self.assertFalse(r["live_gate"]);self.assertFalse(r["promotion"])
            self.assertIsNone(r["realized_eur"])
    def test_audit_no_database_mutation_and_detects_same_size_tamper(self):
        import hashlib
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"joint"
            run(p)
            db=p/"exits"/"shadow.sqlite"
            before=hashlib.sha256(db.read_bytes()).hexdigest()
            self.assertEqual(audit_joint(p)["verified_fixture_conversions"],26)
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),before)
            fx=p/"eur"/"muse636-01.json"
            original=fx.read_text()
            fx.write_text(original.replace('"gross_indicative_eur": "8.00"','"gross_indicative_eur": "9.00"'))
            with self.assertRaises(ValueError):audit_joint(p)
    def test_capacity_failure_preserves_censor_marker(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/"joint"
            with patch("joint.observer_fixture",side_effect=Capacity("fixture exceeds allocation")):
                with self.assertRaises(Capacity):run(p)
            self.assertEqual(json.loads((p/"metadata"/"failure.json").read_text())["status"],"CENSORED")
            self.assertFalse((p/"metadata"/"report.json").exists())

if __name__=="__main__":unittest.main()
