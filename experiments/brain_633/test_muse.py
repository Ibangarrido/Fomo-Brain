import json, tempfile, unittest, os
from pathlib import Path
from shadow import Collector
from muse_audit import audit, quantiles
from exit_replay import replay
from exit_guard import assess
from quote_probe import SOL

class MuseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
    def capture(self):
        c=Collector(self.root/"session",0,100)
        c.ack("solana",1);c.ack("portal",1)
        c.event("solana",dict(kind="create",mint="m",signature="s",log_index=1,source_ts_unix=2),5)
        c.event("portal",dict(kind="create_notice",mint="m",signature="s"),3)
        c.event("portal",dict(kind="create_notice",mint="missing",signature="other"),4)
        c.disconnect("solana",99,"close");c.disconnect("portal",99,"close")
        c.finish("fixture","synthetic")
        return c.out
    def test_gate_never_passes_replay(self):
        r=audit(self.capture());self.assertFalse(r["allow_24h"]);self.assertFalse(r["coverage_proven"])
        self.assertEqual(r["birth_discordances"]["unresolved_single_source"],1)
        self.assertEqual(r["latencies_s"]["solana"]["p99"],3)
        self.assertIsNone(r["latencies_s"]["portal"]["p99"])
    def test_chain_tamper(self):
        path=self.capture();p=next(path.glob("journal-*"));p.write_bytes(p.read_bytes().replace(b'"kind":"create"',b'"kind":"xxxxx"',1))
        with self.assertRaises(ValueError):audit(path)
    def test_chain_truncate(self):
        path=self.capture();p=next(path.glob("journal-*"));p.write_bytes(b"".join(p.read_bytes().splitlines(keepends=True)[:-1]))
        with self.assertRaises(ValueError):audit(path)
    def test_percentiles(self):
        self.assertEqual(quantiles([1,2,3,4]),dict(n=4,p50=2,p95=4,p99=4))
        self.assertIsNone(quantiles([])["p50"])
    def test_zero_mark_no_liquidity(self):
        p=dict(mint="m",quote_mint=SOL,quantity_raw=100,cost_raw=1000)
        r=assess(p,dict(indicative_out_raw=0,liquidity_verified=False),100)
        self.assertEqual(r["stop_state"],"STOP_INDICATIVE_PENDING")
        self.assertIsNone(r["realized_raw"])
    def test_stop_not_erased_by_other_quote(self):
        p=dict(mint="m",quote_mint=SOL,quantity_raw=100,cost_raw=1000)
        q=dict(mint="m",quote_mint=SOL,input_raw=100,minimum_out_raw=950,cost_raw=0,
            observed_at=100,continuous_observation=True,route_available=True,liquidity_verified=True,
            provider_evidence_verified=True,indicative_out_raw=0)
        self.assertEqual(assess(p,q,101)["stop_state"],"STOP_INDICATIVE_PENDING")
    def test_exact_422(self):
        path=os.environ.get("BRAIN422_ZIP")
        if not path:self.skipTest("requires #422")
        r=replay(Path(path));self.assertEqual(r["cohort"],105);self.assertEqual(r["verified_exits"],0)
        self.assertEqual(r["states"]["STOP_INDICATIVE_PENDING"],66)
        bro=next(x for x in r["rows"] if x.get("symbol")=="BRO")
        self.assertGreater(bro["low_liquidity_interval_s"],300)
        self.assertIsNone(bro["realized_counterfactual_eur"])

    def test_version_1_censored_no_retry(self):
        from probe import transaction_observation
        from unittest.mock import patch
        with patch("probe.rpc",return_value={"status":"UNKNOWN","rpc_code":-32015,"reason":"unsupported_transaction_version"}) as mock:
            r=transaction_observation("signature")
        self.assertEqual(mock.call_count,1)
        self.assertEqual(mock.call_args.args[1][1]["maxSupportedTransactionVersion"],0)
        self.assertEqual(r["status"],"CENSORED")
    def test_long_run_locked(self):
        import asyncio
        from shadow import live
        with self.assertRaises(ValueError):asyncio.run(live(self.root/"long",86400))
