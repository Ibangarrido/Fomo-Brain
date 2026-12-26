"""Offline regression of the low-liquidity stop gate; never loads a live ledger."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import brain_clean_v1 as brain
import brain_clean_v1_paper2 as paper2
from test_brain_clean_v1 import sample

FIXTURE = json.loads((Path(__file__).parent / "tests/fixtures/bro_418.json").read_text())

def bro_state(paper=True):
    state = paper2.seed() if paper else brain.new_state()
    pos = copy.deepcopy(FIXTURE["position"])
    state["cash"] = 90.0
    state["positions"][pos["key"]] = pos
    return state, pos["key"]

def quote(key, ts, price, liquidity):
    q = sample(50000, ts, key=key, price=price)
    q.update(address=key.split(":")[0], pool=key.split(":")[1],
             symbol="BRO", liquidity=liquidity)
    return q

def bro_quotes(key):
    prior = FIXTURE["prior_quote"]
    recovery = FIXTURE["recovery_quote"]
    # Documented scenario: exact prior price/time; first-low liquidity amount
    # carried forward hypothetically because prior liquidity is unavailable.
    low = quote(key, prior["ts"], prior["price"],
                FIXTURE["first_low_liquidity"]["liquidity_usd"])
    high = quote(key, recovery["ts"], recovery["price"], recovery["liquidity_usd"])
    return low, high

class LowLiquidityStopTests(unittest.TestCase):
    def test_bro_censors_first_observed_breach_not_recovery(self):
        state, key = bro_state()
        low, high = bro_quotes(key)
        report = brain.step(state, [low], low["ts"])
        self.assertEqual(report["counts"].get("paper2_stop_censored_low_liquidity"), 1)
        self.assertNotIn(key, state["positions"])
        censored = state["isolated_positions"][key]["censored_stop"]
        self.assertEqual(censored["quote_ts"], low["ts"])
        self.assertAlmostEqual(censored["observed_move_pct"], -81.40163934426229)
        self.assertEqual(censored["liquidity_usd"], 9794.25)
        self.assertIsNone(censored["realizable_proceeds_eur"])
        self.assertIsNone(censored["simulated_proceeds_eur"])
        self.assertFalse(censored["execution_verified"])
        self.assertEqual(state["cash"], 90)
        self.assertEqual(state["closed"], [])
        # Serialization simulates a restart, not an existing ledger write.
        state = json.loads(json.dumps(state))
        result = brain.step(state, [high], high["ts"])
        self.assertNotIn("paper_exit", result["counts"])
        self.assertEqual(state["isolated_positions"][key]["censored_stop"], censored)
        self.assertEqual(state["cash"], 90)
        self.assertEqual(state["closed"], [])
        summary = brain.learning_summary(state)["stop_overshoot_audit"]
        self.assertEqual(summary["stop_exits"], 0)
        self.assertEqual(summary["censored_low_liquidity_stops"], 1)
        self.assertEqual(summary["observed_stop_events_including_censored"], 1)
        self.assertEqual(summary["excessive_stop_events_including_censored"], 1)

    def test_control_unchanged(self):
        state, key = bro_state(False)
        low, high = bro_quotes(key)
        report = brain.step(state, [low], low["ts"])
        self.assertEqual(report["counts"].get("position_low_liquidity_hold"), 1)
        self.assertIn(key, state["positions"])
        brain.step(state, [high], high["ts"])
        self.assertAlmostEqual(state["cash"], 90 + FIXTURE["legacy_proceeds_eur"])

    def test_low_liquidity_without_stop_or_at_target_unchanged(self):
        for ratio in (0.86, 1.25):
            with self.subTest(ratio=ratio):
                state, key = bro_state()
                p = state["positions"][key]
                q = quote(key, p["entry_quote_ts"] + 40, p["entry_price"] * ratio, 9999)
                report = brain.step(state, [q], q["ts"])
                self.assertEqual(report["counts"].get("position_low_liquidity_hold"), 1)
                self.assertIn(key, state["positions"])
                self.assertEqual(state["closed"], [])

    def test_normal_liquid_stop_and_target_unchanged(self):
        for ratio, reason in ((0.7,"stop_15pct"), (1.3,"target_25pct")):
            state, key = bro_state()
            p = state["positions"][key]
            q = quote(key, p["entry_quote_ts"] + 40, p["entry_price"] * ratio, brain.MIN_LIQ)
            brain.step(state, [q], q["ts"])
            self.assertEqual(state["closed"][0]["exit_reason"], reason)
            self.assertFalse(state["closed"][0]["execution_verified"])
            self.assertAlmostEqual(state["cash"], 90 + p["units"] * q["price"] * .99)

    def test_zero_liquidity_and_exact_threshold_censor(self):
        state, key = bro_state()
        p = state["positions"][key]
        q = quote(key, p["entry_quote_ts"] + 40, p["entry_price"] * .85, 0)
        brain.step(state, [q], q["ts"])
        self.assertEqual(state["isolated_positions"][key]["censored_stop"]["liquidity_usd"], 0)
        self.assertEqual(state["cash"], 90)

    def test_stale_duplicate_future_and_invalid_price_never_trigger(self):
        for kind in ("stale", "duplicate", "future", "older", "invalid_price"):
            with self.subTest(kind=kind):
                state, key = bro_state()
                low, _ = bro_quotes(key)
                now = low["ts"]
                if kind == "stale":
                    now += brain.MAX_AGE_SECONDS + 1
                elif kind == "duplicate":
                    state["history"][key] = [dict(low)]
                elif kind == "future":
                    now -= 61
                elif kind == "older":
                    state["history"][key] = [{**low,"ts":now+1}]
                else:
                    low["price"] = 0
                brain.step(state, [low], now)
                self.assertIn(key, state["positions"])
                self.assertEqual(state["cash"], 90)
                self.assertEqual(state["closed"], [])
                self.assertNotIn(key, state.get("isolated_positions",{}))

    def test_existing_closed_and_other_active_exit_preserved(self):
        state, key = bro_state()
        state["cash"] = 70
        prior_closed = {"key":"past:pool","exit_reason":"stop_15pct",
                        "observed_move_pct":-30,"pnl_eur":-10}
        state["closed"] = [copy.deepcopy(prior_closed)]
        state["positions"]["other:pool"] = {"key":"other:pool","symbol":"OTHER",
                                         "entry_price":1,"cost":10,"units":9.9}
        low, _ = bro_quotes(key)
        other = quote("other:pool",low["ts"],.7,15000)
        brain.step(state, [low,other], low["ts"])
        self.assertEqual(state["closed"][0], prior_closed)
        self.assertEqual(state["closed"][1]["key"], "other:pool")
        self.assertAlmostEqual(state["cash"],70+9.9*.7*.99)
        self.assertEqual(state["isolated_positions"][key]["cost"],10)
        summary = brain.learning_summary(state)["stop_overshoot_audit"]
        self.assertEqual(summary["observed_stop_events_including_censored"],3)
        self.assertEqual(summary["excessive_stop_events_including_censored"],3)

    def test_same_poll_entry_veto_and_no_reentry_after_recovery(self):
        state, key = bro_state()
        low, high = bro_quotes(key)
        candidate = sample(60000, low["ts"])
        with patch.object(brain, "staircase", return_value=(True,"staircase_confirmed")), patch.object(brain, "recent_crash_risk", return_value=False):
            report = brain.step(state, [low,candidate], low["ts"])
            self.assertNotIn("mint:pool", state["positions"])
            self.assertEqual(report["counts"]["paper2_active_exit_coverage_degraded"], 1)
            other_pool = {**high,"key":key.split(":")[0]+":other","pool":"other"}
            brain.step(state, [other_pool], high["ts"])
            self.assertNotIn(other_pool["key"], state["positions"])
            self.assertEqual(state["cash"], 90)
            self.assertEqual(state["closed"], [])

if __name__ == "__main__":
    unittest.main()
