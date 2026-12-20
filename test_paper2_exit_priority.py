import copy
import io
import json
import unittest
from unittest.mock import patch
import brain_clean_v1 as brain
import brain_clean_v1_paper2 as paper2
from test_brain_clean_v1 import sample

class ExitPriorityTests(unittest.TestCase):
    def test_isolated_rotation_does_not_starve_active_or_watches(self):
        state = paper2.seed()
        state["positions"] = {"active:pool": {"cost": 10}}
        state["isolated_positions"] = {f"iso{i:02}:pool": {"cost": 10} for i in range(18)}
        state["watchlist"] = {f"watch{i}:pool": {"ts": 1000} for i in range(5)}
        before = copy.deepcopy(state["isolated_positions"])
        covered = set()
        for _ in range(9):
            chosen = brain.tracking_priority(state, now=2000)
            self.assertEqual(chosen[0], "active")
            self.assertLessEqual(len(chosen), 8)
            self.assertEqual(len(state["tracking_coverage"]["selected_watch_contracts"]), 2)
            covered.update(state["tracking_coverage"]["selected_isolated_contracts"])
            state = json.loads(json.dumps(state))
        self.assertEqual(covered, {f"iso{i:02}" for i in range(18)})
        self.assertEqual(state["isolated_positions"], before)
        self.assertEqual(state["cash"], 100)

    def test_tracked_http_before_profiles(self):
        calls = []
        def http(req, timeout):
            calls.append(req.full_url)
            return io.BytesIO(b"[]")
        with patch.object(brain.urllib.request, "urlopen", side_effect=http), patch.object(brain.time, "sleep"):
            brain.fetch_pairs(queries=(), tracked_addresses=("active", "isolated"))
        self.assertIn("/solana/active", calls[0])
        self.assertIn("/solana/isolated", calls[1])
        self.assertIn("token-profiles", calls[2])

    def test_missing_active_blocks_entry_but_not_other_stop(self):
        state = paper2.seed()
        def pos(key):
            return {"key":key, "symbol":key, "entry_price":1.0, "units":9.9, "cost":10}
        state["positions"] = {"lost:pool":pos("lost:pool"), "stop:pool":pos("stop:pool")}
        state["cash"] = 80
        row = sample(60000, 2000, key="mint:pool")
        stop = sample(50000, 2000, key="stop:pool", price=0.7)
        stop.update(address="stop", symbol="STOP")
        with patch.object(brain, "staircase", return_value=(True,"staircase_confirmed")):
            report = brain.step(state, [row,stop], 2000)
        self.assertNotIn("mint:pool", state["positions"])
        self.assertEqual(report["counts"]["paper2_active_exit_coverage_degraded"], 1)
        self.assertIn("lost:pool", state["positions"])
        self.assertNotIn("stop:pool", state["positions"])
        self.assertEqual(len(state["closed"]), 1)
        self.assertFalse(state["closed"][0]["execution_verified"])
        self.assertAlmostEqual(state["cash"], 80 + 9.9*0.7*0.99)
        # No missing quote on next poll -> entry can be considered normally.
        healthy = sample(60000, 2040, key="lost:pool", price=1)
        healthy.update(address="lost",symbol="LOST")
        row = {**row, "ts": 2040}
        with patch.object(brain, "staircase", return_value=(True,"staircase_confirmed")):
            report = brain.step(state, [row,healthy], 2040)
        self.assertIn("mint:pool", state["positions"])

    def test_control_does_not_gain_new_entry_veto(self):
        state = brain.new_state()
        state["positions"]["lost:pool"] = {"key":"lost:pool","symbol":"LOST","entry_price":1,"units":9.9,"cost":10}
        with patch.object(brain, "staircase", return_value=(True,"staircase_confirmed")):
            brain.step(state, [sample(60000,2000)], 2000)
        self.assertIn("mint:pool", state["positions"])

if __name__ == "__main__":
    unittest.main()
