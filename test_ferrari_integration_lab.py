import tempfile
import unittest
from ferrari_radar_batch_lab import plan,batch_urls,verified_pairs
from ferrari_checkpoint_lab import CheckpointJournal
from ferrari_watchdog_lab import diagnose

def address(i):
    return "1"*32+"23456789ABCDEFGHJKLMNPQRSTUVWXYZ"[i]

class IntegrationBench(unittest.TestCase):
    def test_radar_restart_and_gap(self):
        with tempfile.TemporaryDirectory() as d:
            j=CheckpointJournal(d)
            initial={"portfolio_id":"ferrari-checkpoint-lab","cash":100,"cursor":0}
            seq=j.save("initial",initial,0)
            isolated=[address(i) for i in range(7)]
            watches=[address(i) for i in range(7,17)]
            cases=[address(17),address(18)]
            p=plan([],isolated,watches,cases,initial["cursor"])
            requested=p["active"]+p["discovery"]+p["isolated"]
            self.assertEqual(len(p["discovery"]),10)
            self.assertEqual(len(batch_urls(requested)),1)
            payload=[{"chainId":"solana","baseToken":{"address":a},"pairAddress":"pool"+str(i)} for i,a in enumerate(requested)]
            pairs=verified_pairs(payload,requested)
            self.assertEqual(len(pairs),12)
            state={**initial,"cursor":2,"observed":len(pairs)}
            self.assertEqual(j.save("poll-1",state,seq),2)
            restored=CheckpointJournal(d)
            self.assertEqual(restored.latest(),(2,state))
            self.assertEqual(restored.save("poll-1",state,seq),2)
            next_plan=plan([],isolated,watches,cases,state["cursor"])
            self.assertNotEqual(p["isolated"],next_plan["isolated"])
            self.assertTrue(set(cases)<=set(next_plan["discovery"]))
            runs=[{"id":1,"branch":"main","event":"schedule","created_at":"2026-12-07T08:00:00Z","engine":"success","engine_completed_at":"2026-12-07T08:10:00Z","status":"completed"}]
            self.assertEqual(diagnose(runs,"2026-12-07T09:00:00Z")["status"],"COVERAGE_GAP")
            self.assertEqual(restored.latest()[1]["cash"],100)
    def test_invalid_feed_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            j=CheckpointJournal(d)
            state={"portfolio_id":"ferrari-checkpoint-lab","cash":100}
            j.save("initial",state,0)
            with self.assertRaises(ValueError):
                verified_pairs({"error":"rate limited"},[address(0)])
            self.assertEqual(j.latest(),(1,state))
            with self.assertRaises(ValueError):
                j.save("stale",state,0)
            self.assertEqual(j.latest(),(1,state))
if __name__=="__main__":
    unittest.main()
