import json,tempfile,unittest
from pathlib import Path
from shadow import Collector
from muse_gate import audit

class MuseGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out=Path(self.tmp.name)/"sample"
    def capture(self):
        c=Collector(self.out,10000,13600)
        c.ack("solana",10001);c.ack("portal",10001)
        c.event("solana",dict(kind="create",mint="m",signature="s",log_index=1,source_ts_unix=10009),10011)
        c.event("portal",dict(kind="create_notice",mint="m",signature="s"),10010)
        c.event("portal",dict(kind="create_notice",mint="m",signature="s"),10012)
        c.disconnect("portal",10100,"no_frame_timeout");c.ack("portal",10150)
        c.disconnect("portal",13600,"end");c.disconnect("solana",13600,"end")
        return c.finish("duration","synthetic")
    def test_per_source_not_common_only(self):
        r=self.capture();a=audit(self.out)
        self.assertGreater(r["common_transport_fraction"],.95)
        self.assertFalse(a["checks"]["source_uptime_each"])
        self.assertEqual(a["unexplained_gaps"],0)
        self.assertEqual(a["duplicate_journal_events"],0)
        self.assertEqual(a["repeated_notifications"],1)
    def test_unknown_coverage_and_no_live_pass(self):
        self.capture();a=audit(self.out)
        self.assertFalse(a["checks"]["independent_coverage"])
        self.assertFalse(a["checks"]["actual_live_window"])
        self.assertFalse(a["checks"]["latency_reported"])
        self.assertFalse(a["passed"])
    def test_latency_and_diff(self):
        r=self.capture()
        self.assertEqual(r["latency_by_source"]["solana"],dict(n=1,median=2,p95=2,p99=2))
        self.assertEqual(r["finalized_delay"]["p99"],1)
        self.assertIsNone(r["latency_by_source"]["portal"]["p99"])
    def test_unmatched_birth_and_tamper(self):
        self.capture()
        p=self.out/"summary.json";r=json.loads(p.read_text())
        r["birth_rows"].append(dict(status="portal_only",mint="x",signature="x"))
        p.write_text(json.dumps(r))
        self.assertFalse(audit(self.out)["checks"]["discordances_explained"])
        j=next(self.out.glob("journal-*.jsonl"))
        j.write_text(j.read_text().replace("no_frame_timeout","tampered"))
        self.assertFalse(audit(self.out)["checks"]["journal_integrity"])
if __name__=="__main__":unittest.main()
