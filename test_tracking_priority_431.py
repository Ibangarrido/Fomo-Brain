"""Offline selector regression; never reads/writes a live portfolio or network."""
import copy
import json
import unittest
from unittest.mock import patch
import brain_clean_v1 as brain

NOW = 2000

def fixture(active=0, isolated=15, watch=63):
    state = brain.new_state()
    state["positions"] = {f"active{i:02}:pool": {"cost": 10} for i in range(active)}
    state["isolated_positions"] = {f"isolated{i:02}:pool": {"cost": 10, "realizable_value_eur": None}
                                  for i in range(isolated)}
    state["watchlist"] = {f"watch{i:02}:pool": {"ts": NOW - 1} for i in range(watch)}
    return state

class Tracking431Tests(unittest.TestCase):
    def assert_allocation(self, state, active, radar, iso):
        chosen = brain.tracking_priority(state, now=NOW)
        cov = state["tracking_coverage"]
        self.assertEqual(len(cov["selected_active_contracts"]), active)
        self.assertEqual(len(cov["selected_watch_contracts"]), radar)
        self.assertEqual(len(cov["selected_isolated_contracts"]), iso)
        self.assertEqual(chosen, cov["requested_contracts"])
        self.assertEqual(len(chosen), len(set(chosen)))
        self.assertLessEqual(len(chosen), 8)
        self.assertEqual(chosen[:active], cov["selected_active_contracts"])
        self.assertIsNone(next(iter(state["isolated_positions"].values()), {}).get("realizable_value_eur"))
        return cov

    def test_266_shape_and_independent_rotation(self):
        state = fixture()
        ledger = copy.deepcopy(state)
        seen_watch, seen_iso = set(), set()
        for i in range(15):
            cov = self.assert_allocation(state, 0, 7, 1)
            seen_watch.update(cov["selected_watch_contracts"])
            seen_iso.update(cov["selected_isolated_contracts"])
            if i == 8:
                self.assertEqual(len(seen_watch), 63)
            state = json.loads(json.dumps(state))
        self.assertEqual(len(seen_iso), 15)
        for key in ledger:
            self.assertEqual(state[key], ledger[key])

    def test_all_normal_active_counts(self):
        for active in range(4):
            with self.subTest(active=active):
                self.assert_allocation(fixture(active), active, 7 - active, 1)

    def test_no_isolated_lends_slot_to_radar(self):
        self.assert_allocation(fixture(3, 0), 3, 5, 0)

    def test_active_overflow_is_explicit(self):
        state = fixture(10)
        cov = self.assert_allocation(state, 8, 0, 0)
        self.assertEqual(len(cov["unselected_active_contracts"]), 2)
        self.assertEqual(cov["active_contracts_over_normal_limit"], 7)
        self.assertEqual(cov["watch_cursor"], 0)
        self.assertEqual(cov["isolated_cursor"], 0)

    def test_mint_overlap_dedup_and_eligibility(self):
        state = fixture(1, 2, 1)
        state["positions"]["active00:otherpool"] = {}
        state["isolated_positions"]["active00:thirdpool"] = {}
        state["isolated_positions"]["isolated00:otherpool"] = {}
        state["watchlist"].update({"active00:pool": {"ts": NOW},
                                   "isolated01:pool": {"ts": NOW},
                                   "watch00:otherpool": {"ts": NOW},
                                   "expired:pool": {"ts": NOW-86401},
                                   "quarantined:pool": {"ts": NOW, "anomaly_seen": True}})
        cov = self.assert_allocation(state, 1, 1, 1)
        self.assertEqual(cov["pending_watch_contracts"], 1)
        self.assertEqual(cov["pending_isolated_contracts"], 2)

    def test_signal_fallback_never_consumes_isolated_slots(self):
        state = fixture(0, 15, 0)
        state["history"] = {f"isolated{i:02}:pool": [{"address": f"isolated{i:02}", "ts": NOW}]
                            for i in range(15)}
        with patch.object(brain, "gate", return_value=None):
            cov = self.assert_allocation(state, 0, 0, 1)
        self.assertEqual([x for x in cov["requested_contracts"] if x.startswith("isolated")],
                         cov["selected_isolated_contracts"])

if __name__ == "__main__":
    unittest.main()
