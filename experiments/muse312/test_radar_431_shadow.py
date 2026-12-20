import os
import unittest
from unittest.mock import patch

import radar_431_shadow as shadow


class ShadowRegression(unittest.TestCase):
    def setUp(self):
        self.state, self.baseline = shadow.source(os.environ["SHADOW_SOURCE_ZIP"])
        self.population = shadow.eligible(self.state, self.baseline["reference_ts"])

    def no_network(self, address, timeout):
        return []

    def make_poll(self, n, fetch=None):
        return shadow.poll(self.state, self.baseline, self.population, n,
                           fetch=fetch or self.no_network, pause=lambda _: None)

    def test_exact_baseline_and_rotation(self):
        self.assertEqual(len(self.population["radar"]), 70)
        self.assertEqual(len(self.population["isolated"]), 18)
        polls = [self.make_poll(i) for i in range(1, 22)]
        self.assertTrue(all(p["allocation_ok"] and p["cursor_ok"] for p in polls))
        self.assertTrue(all(p["allocation"]["radar"] == 7 for p in polls))
        radar = [a for p in polls for a in p["groups"]["radar"]]
        isolated = [a for p in polls for a in p["groups"]["isolated"]]
        self.assertEqual(len(set(radar[:70])), 70)
        self.assertEqual(len(set(isolated[:18])), 18)
        self.assertEqual(shadow.protected_digest(self.state), self.baseline["protected_sha256"])
        report = shadow.summarize(polls, self.population)
        self.assertFalse(report["passes"])
        self.assertEqual(report["totals"]["radar"]["received"], 0)
        self.assertEqual(report["totals"]["radar"]["missing"], 147)

    def test_three_active_priority(self):
        for i in range(3):
            self.state["positions"][f"synthetic{i}:pool"] = {}
        self.baseline["protected_sha256"] = shadow.protected_digest(self.state)
        self.population = shadow.eligible(self.state, self.baseline["reference_ts"])
        p = self.make_poll(1)
        self.assertTrue(p["allocation_ok"] and p["cursor_ok"])
        self.assertEqual(p["allocation"]["radar"], 4)
        self.assertEqual(p["allocation"]["active"], 3)
        self.assertEqual(p["allocation"]["isolated"], 1)
        self.assertEqual(set(p["groups"]["active"]), {"synthetic0", "synthetic1", "synthetic2"})

    def test_positive_exact_quote_is_not_any_pair(self):
        address = self.population["radar"][0]
        expected = shadow.targets(self.state, "radar", address, self.baseline["reference_ts"])[0]["pair"]
        def pair(pool, price):
            return {"chainId":"solana", "baseToken":{"address":address}, "pairAddress":pool,
                    "priceUsd":price, "liquidity":{"usd":10000}, "volume":{"h1":6000}}
        import time
        for pool, price, should_receive in (("other","0.1",False), (expected,"0",False), (expected,"0.1",True)):
            row = shadow.observe_address(self.state, "radar", address, self.baseline["reference_ts"],
                                         time.monotonic()+10, lambda a,t:[pair(pool,price)])
            self.assertEqual(row["received"], should_receive)

    def test_error_counts_as_missing_and_cursor_advances(self):
        def timeout(address, seconds):
            raise TimeoutError("synthetic")
        p = self.make_poll(1, timeout)
        self.assertEqual(p["counts"]["radar"], {"selected":7,"attempted":7,"received":0,"missing":7})
        self.assertEqual(p["cursors_after"]["watch_cursor"], 7)
        self.assertTrue(all(r["error"] for r in p["observations"]))

    def test_three_distinct_runs_and_majority_required(self):
        import time
        def exact_quote(address, timeout):
            for group in ("radar", "isolated"):
                target = shadow.targets(self.state, group, address, self.baseline["reference_ts"])
                if target:
                    return [{"chainId":"solana","baseToken":{"address":address},
                             "pairAddress":target[0]["pair"],"priceUsd":"0.001",
                             "pairCreatedAt":int(time.time()*1000)-120000,
                             "liquidity":{"usd":10000},"volume":{"h1":7000}}]
            return []
        polls = []
        for i in range(21):
            with patch.dict(os.environ, {"GITHUB_RUN_ID": str(i//7+1)}):
                polls.append(self.make_poll(i+1, exact_quote))
        summary = shadow.summarize(polls, self.population)
        self.assertTrue(summary["passes"])
        self.assertEqual(summary["radar_polls_with_exact_quote"],21)
        self.assertEqual(summary["quoted_pool_age_counts"]["0_to_3min"],147)
        self.assertFalse(shadow.summarize(polls[:14],self.population)["passes"])


if __name__ == "__main__":
    unittest.main()

