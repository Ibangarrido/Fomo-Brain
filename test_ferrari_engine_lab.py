import tempfile
import unittest
from ferrari_engine_lab import cycle
from ferrari_checkpoint_lab import CheckpointJournal

class EngineTests(unittest.TestCase):
    def test_cycle(self):
        a="1"*32+"2"
        first={"contract":a,"pool":"pool","ts":100,"verified":True,"price":1,"liquidity":6000,"volume1h":5000}
        second={**first,"ts":160,"price":1.3,"volume1h":6000}
        e={"active":[],"isolated":[],"watches":[a],"cases":[],
           "payload":[{"chainId":"solana","baseToken":{"address":a},"pairAddress":"pool"}],
           "runs":[],"now_iso":"2026-12-07T10:00:00Z","closed":[{"pnl_eur":-2}],
           "trials":[],"cutoff":90,"current":{**second,"cap":20000,"buy_ratio":0.7},
           "history":[],"first":first,"second":second,"quotes":[first,second],"events":[],"now_ts":160}
        with tempfile.TemporaryDirectory() as d:
            s=cycle(d,"one",e)
            self.assertEqual(s["cash"],100)
            self.assertTrue(s["report"]["confirmed"])
            self.assertEqual(s["report"]["observed_pairs"],1)
            self.assertEqual(s["report"]["losses"]["loss_rows"],1)
            self.assertEqual(len(s["report"]["exit_comparison"]),12)
            self.assertEqual(s["report"]["learning"]["status"],"INSUFFICIENT_EVIDENCE")
            self.assertEqual(cycle(d,"one",e),s)
            with self.assertRaises(ValueError):
                cycle(d,"two",{**e,"payload":{}})
            self.assertEqual(CheckpointJournal(d).latest(),(1,s))
            self.assertEqual(cycle(d,"two",e)["cursor"],4)
