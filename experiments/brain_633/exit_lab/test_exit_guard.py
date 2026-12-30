import os
import unittest
from dataclasses import replace
from decimal import Decimal as D
from exit_guard import Quote, evaluate_exit, evaluate_entry_evidence, exact_quote, cadence_gate
from replay_422 import replay

class GuardTest(unittest.TestCase):
    def setUp(self):
        self.quote=Quote("mint:pool",D("123"),1000,D("9794.25"),D("8"),D("1.5"),D(".10"),D(".20"),"simulated_pool","fixture","a"*64,True)
    def quote(self,**changes):
        return replace(self.quote,**changes)
    def test_bro_low_liquidity_not_gate(self):
        a=evaluate_exit(key="mint:pool",units=D("123"),now=1000,observed_move_pct=-81.4,quote=self.quote)
        self.assertTrue(a["stop_intent"]);self.assertFalse(a["held_by_min_liquidity"]);self.assertEqual(a["net_eur"],"7.70")
    def test_bro_missing_route_not_retained(self):
        a=evaluate_exit(key="mint:pool",units=123,now=1000,observed_move_pct=-81.4)
        self.assertEqual(a["classification"],"censored");self.assertIsNone(a["net_eur"]);self.assertFalse(a["held_by_min_liquidity"])
    def test_monitoring_gap_censored_even_with_quote(self):
        a=evaluate_exit(key="mint:pool",units=123,now=1000,observed_move_pct=-49.1,quote=self.quote,known_gap=True)
        self.assertTrue(a["stop_intent"]);self.assertFalse(a["protected"]);self.assertEqual(a["reason"],"monitoring_gap");self.assertIsNone(a["net_eur"])
    def test_jump_not_imputed_at_stop(self):
        a=evaluate_exit(key="mint:pool",units=123,now=1000,observed_move_pct=-39.28,quote=replace(self.quote,gross_after_impact_eur=D("5.95")))
        self.assertEqual(a["net_eur"],"5.65")
    def test_no_stop_above_threshold(self):
        a=evaluate_exit(key="mint:pool",units=123,now=1000,observed_move_pct=-14.999)
        self.assertFalse(a["stop_intent"])
    def test_unknown_mark(self):
        a=evaluate_exit(key="mint:pool",units=123,now=1000,observed_move_pct=None)
        self.assertEqual(a["classification"],"censored")
    def test_freshness_boundary(self):
        for now, expected in [(1120,True),(1120.001,False),(999,False)]:
            with self.subTest(now=now):
                net,_=exact_quote(self.quote,key="mint:pool",units=123,now=now)
                self.assertEqual(net is not None,expected)
    def test_wrong_size_pair(self):
        for key,units in [("mint:pool",124),("mint:wrong",123),("mint:pool",0)]:
            with self.subTest(key=key,units=units):
                net,_=exact_quote(self.quote,key=key,units=units,now=1000)
                self.assertIsNone(net)
    def test_invalid_missing_fields_fail_closed(self):
        for change in ({"simulation_verified":False},{"response_sha256":"x"},{"provider":""},{"route":"UNVERIFIED"},{"fees_eur":D("-1")},{"liquidity_usd":D("0")},{"impact_pct":D("NaN")},{"slippage_reserve_eur":D("100")},{"gross_after_impact_eur":None}):
            with self.subTest(change=change):
                net,_=exact_quote(replace(self.quote,**change),key="mint:pool",units=123,now=1000)
                self.assertIsNone(net)
    def test_gate_after_reconnect_requires_recent_distinct_obs(self):
        self.assertFalse(cadence_gate([1000,1000],now=1000)[0])
        self.assertFalse(cadence_gate([300,999,1000],now=1000)[0])
        self.assertFalse(cadence_gate([800,900,1000],now=1000,gap_known=True)[0])
        self.assertTrue(cadence_gate([800,900,1000],now=1000)[0])
    def test_active_unmonitored_blocks(self):
        self.assertFalse(cadence_gate([800,900,1000],now=1000,active_unmonitored=True)[0])
    def test_no_entries_even_when_hypothetical_pass(self):
        a=evaluate_entry_evidence(key="mint:pool",units=123,now=1000,observed_times=[800,900,1000],quote=self.quote)
        self.assertTrue(a["would_pass_hypothetical"]);self.assertFalse(a["entries_authorized"])
    def test_missing_route_hypothetical_gate(self):
        a=evaluate_entry_evidence(key="mint:pool",units=123,now=1000,observed_times=[800,900,1000])
        self.assertFalse(a["would_pass_hypothetical"])
    def test_real_replay_pinned(self):
        path=os.environ.get("REPLAY_422_ZIP")
        if not path:self.skipTest("REPLAY_422_ZIP required for exact historical fixture")
        s,rs=replay(path)
        self.assertEqual(len(rs),105);self.assertEqual(s["stops"],66);self.assertEqual(s["historical_excessive_stops"],39);self.assertEqual(s["replay_censored"],105);self.assertIsNone(s["corrected_excessive_stops"])
        bysymbol={r["symbol"]:r for r in rs}
        for symbol,cause in {"XEXE":"monitoring_blindness","BITCOINU":"poll_jump","BRO":"liquidity_retention","ATTENTION":"blind_luck_censored"}.items():
            self.assertEqual(bysymbol[symbol]["diagnostic_cause"],cause)
            self.assertIsNone(bysymbol[symbol]["counterfactual_net_eur"])
        self.assertTrue(bysymbol["BRO"]["stop_not_held_by_min_liquidity"])
    def test_bad_zip_hash_rejected(self):
        import tempfile
        with tempfile.NamedTemporaryFile() as f:
            f.write(b"not input");f.flush()
            with self.assertRaises(ValueError):replay(f.name)

if __name__=="__main__":unittest.main()
