import os
import unittest
from dataclasses import replace
from decimal import Decimal as D
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from stateful_exit import StopMonitor, Quote
from classify_422 import classify, replay

class StatefulExitTest(unittest.TestCase):
    def setUp(self):
        self.monitor=StopMonitor("mint:pool", D("10"), D("1"), 1000)
        self.raw=b"synthetic response; not independent provider evidence"
        self.q=Quote("mint:pool",D("10"),1030,D("9794.25"),D("8"),D("1.5"),D(".10"),D(".20"),"fixture","fixture",sha256(self.raw).hexdigest(),True)
    def observe(self, price=".84", ts=1030, now=None, **kw):
        return self.monitor.observe(key=kw.pop("key","mint:pool"),price=None if price is None else D(price),
                                    observed_ts=ts,now=ts if now is None else now,**kw)
    def test_exact_frozen_boundary(self):
        self.assertFalse(self.observe(".850001",1010)["stop_intent"])
        self.assertTrue(self.observe(".85",1020)["stop_intent"])
    def test_liquidity_absent_zero_low_does_not_hold(self):
        for liq in (None,0,9794.25):
            with self.subTest(liq=liq):
                self.monitor=StopMonitor("mint:pool",D(10),D(1),1000)
                r=self.observe(liquidity=liq)
                self.assertTrue(r["new_stop_intent"])
                self.assertFalse(r["held_by_min_liquidity"])
                self.assertIsNone(r["realized_eur"])
    def test_latch_survives_recovery(self):
        self.observe()
        r=self.observe("1.2",1040)
        self.assertTrue(r["stop_intent"])
        self.assertFalse(r["new_stop_intent"])
        self.assertEqual(r["first_stop_ts"],1030)
    def test_latch_survives_missing_mark(self):
        self.observe()
        r=self.observe(None,1040)
        self.assertTrue(r["stop_intent"])
        self.assertFalse(r["observation_valid"])
    def test_wrong_identity_cannot_trigger(self):
        self.assertFalse(self.observe(key="mint:wrong")["stop_intent"])
    def test_future_mark_cannot_trigger(self):
        self.assertFalse(self.observe(ts=1040,now=1030)["stop_intent"])
    def test_stale_mark_cannot_trigger(self):
        r=self.observe(ts=1030,now=1151)
        self.assertFalse(r["stop_intent"])
        self.assertTrue(r["gap_detected"])
    def test_duplicate_cannot_trigger(self):
        self.observe("1.02",1030)
        self.assertFalse(self.observe(ts=1030)["stop_intent"])
    def test_out_of_order_cannot_trigger(self):
        self.observe("1.02",1030)
        self.assertFalse(self.observe(ts=1020,now=1040)["stop_intent"])
    def test_clock_regression_cannot_trigger(self):
        self.observe("1.02",1030,now=1040)
        self.assertFalse(self.observe(ts=1035,now=1039)["stop_intent"])
    def test_gap_boundary(self):
        self.assertFalse(self.observe(ts=1120)["gap_detected"])
        self.assertTrue(self.observe(ts=1241)["gap_detected"])
        self.assertTrue(self.observe(ts=1250)["gap_detected"])
    def test_gap_before_stop_not_erased(self):
        self.observe("1.02",ts=1030,known_gap=True)
        r=self.observe(ts=1040)
        self.assertTrue(r["gap_detected"])
        self.assertFalse(r["protected"])
    def test_hash_missing_mismatch_withholds_estimate(self):
        for raw in (None,b"tamper"):
            with self.subTest(raw=raw):
                self.monitor=StopMonitor("mint:pool",D(10),D(1),1000)
                r=self.observe(quote=self.q,response_bytes=raw)
                self.assertEqual(r["quote_status"],"response_integrity_unproven")
                self.assertIsNone(r["structural_unverified_estimate_eur"])
    def test_local_integrity_not_execution(self):
        r=self.observe(quote=self.q,response_bytes=self.raw)
        self.assertEqual(r["structural_unverified_estimate_eur"],"7.70")
        self.assertFalse(r["verified_simulable"])
        self.assertFalse(r["execution_verified"])
        self.assertFalse(r["entries_authorized"])
        self.assertIsNone(r["realized_eur"])
    def test_wrong_quote_size_rejected(self):
        r=self.observe(quote=replace(self.q,units=D(20)),response_bytes=self.raw)
        self.assertEqual(r["quote_status"],"wrong_pair_or_size")
        self.assertIsNone(r["structural_unverified_estimate_eur"])
    def test_quote_before_trigger_rejected(self):
        r=self.observe(quote=replace(self.q,observed_ts=1020),response_bytes=self.raw)
        self.assertEqual(r["quote_status"],"quote_predates_stop")
    def test_later_route_never_retroactive(self):
        self.observe(known_gap=True)
        r=self.observe("1.01",1040,quote=replace(self.q,observed_ts=1040),response_bytes=self.raw)
        self.assertTrue(r["gap_detected"])
        self.assertTrue(r["stop_intent"])
        self.assertFalse(r["protected"])
        self.assertIsNone(r["realized_eur"])

class ReplayTest(unittest.TestCase):
    def test_bad_or_missing_fixture_rejected(self):
        with NamedTemporaryFile() as f:
            f.write(b"bad");f.flush()
            with self.assertRaises(ValueError):replay(f.name)
    def test_unknown_when_retention_chronology_inconsistent(self):
        row={"entry_quote_ts":100,"previous_quote_ts":110,"exit_quote_ts":120,
             "entry_price":1,"previous_quote_price":.8,"observed_move_pct":-22,
             "quote_gap_seconds":10,
             "shadow_exit_audit":{"first_low_liquidity_ts":111,"first_liquidity_recovery_ts":120,"first_low_liquidity_usd":9000}}
        self.assertEqual(classify(row)["pattern"],"unknown")
    def test_unknown_on_inconsistent_gap(self):
        row={"entry_quote_ts":100,"previous_quote_ts":110,"exit_quote_ts":120,
             "entry_price":1,"previous_quote_price":.9,"observed_move_pct":-22,"quote_gap_seconds":200}
        self.assertEqual(classify(row)["pattern"],"unknown")
    def test_exact_archive_all_denominators(self):
        s,rs=replay(os.environ["REPLAY_422_ZIP"])
        self.assertEqual((len(rs),s["historical_stops"],s["historical_excessive_stops"]),(105,66,39))
        self.assertEqual(sum(s["historical_excess_patterns"].values()),39)
        self.assertEqual(s["historical_excess_patterns"],{"monitoring_blindness_pattern":17,"sampled_jump_pattern":21,"liquidity_retention_consistent":1})
        self.assertFalse(any(r["actual_causality_verified"] or r["counterfactual_execution_verified"] for r in rs))
        self.assertEqual(s["counterfactual_censored"],105)
        controls={r["symbol"]:r["pattern"] for r in rs}
        self.assertEqual(controls["BRO"],"liquidity_retention_consistent")
        self.assertEqual(controls["XEXE"],"monitoring_blindness_pattern")
        self.assertEqual(controls["BITCOINU"],"sampled_jump_pattern")
        self.assertEqual(controls["ATTENTION"],"target_sparse_history_censored")

if __name__=="__main__":unittest.main()
