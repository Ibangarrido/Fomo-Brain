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
            self.assertEqual(s["report"]["learning_audit"]["status"],"INSUFFICIENT_EVIDENCE")
            self.assertFalse(s["report"]["learning_audit"]["automatic_rule_changes"])
            self.assertEqual(cycle(d,"one",e),s)
            with self.assertRaises(ValueError):
                cycle(d,"one",{**e,"candidate_id":"different"})
            with self.assertRaises(ValueError):
                cycle(d,"two",{**e,"payload":{}})
            self.assertEqual(CheckpointJournal(d).latest(),(1,s))
            trials=[dict(verified=True,split="holdout",candidate_id="v2",frozen_at=80,entry_ts=100,exit_ts=160,contract=str(i),trial_id=str(i),reason="age",baseline_net=-1,candidate_net=2,exposure=10) for i in range(30)]
            next_state=cycle(d,"two",{**e,"paired_trials":trials,"candidate_id":"v2"})
            self.assertEqual(next_state["cursor"],4)
            self.assertEqual(next_state["report"]["learning_audit"]["status"],"REVIEW_CANDIDATE")
            self.assertEqual(next_state["cash"],100)

    def test_exit_replay_identity_and_gap(self):
        from ferrari_strategy_lab import replay
        first=dict(contract="a",pool="p",ts=100,price=1,verified=True)
        second={**first,"ts":200,"price":0.5}
        self.assertIsNone(replay([first,{**second,"contract":"b"}],.2,.15))
        self.assertIsNone(replay([first,{**second,"pool":"q"}],.2,.15))
        self.assertIsNone(replay([first,second],.2,.15,fee=1.1))
        result=replay([first,second],.2,.15)
        self.assertEqual(result["reason"],"stop")
        self.assertLess(result["net_eur"],-5)
        self.assertFalse(result["execution_verified"])
