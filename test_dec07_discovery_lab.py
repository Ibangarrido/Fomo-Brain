"""Offline regression for experimental discovery; no ledger or network."""
import io
import json
import unittest
from unittest.mock import patch
import brain_clean_v1 as brain


class DiscoveryLabTests(unittest.TestCase):
    def test_malformed_sources_preserve_tracked_quote(self):
        held = {"chainId": "solana", "pairAddress": "pool",
                "baseToken": {"address": "held"}}
        def response(req, timeout):
            url = req.full_url
            if "/tokens/v1/solana/held" in url:
                data = [None, {"chainId": "solana", "baseToken": "bad"}, held]
            elif "token-profiles" in url:
                data = {"unexpected": True}
            else:
                data = {"pairs": [None, {"chainId": "solana",
                         "baseToken": {"address": "bad"}, "pairAddress": 42}, held]}
            return io.BytesIO(json.dumps(data).encode())
        with patch.object(brain.urllib.request, "urlopen", side_effect=response), \
             patch.object(brain.time, "sleep"):
            rows = brain.fetch_pairs(("meme",), ("held",))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["_clean_source"], "tracked")

    def test_nested_malformed_quotes_do_not_poison_poll(self):
        held = {"chainId": "solana", "pairAddress": "original",
                "baseToken": {"address": "held"}}
        bad = [{**held, "pairAddress": "bad" + str(i), **fields}
               for i, fields in enumerate([
                   {"liquidity": "bad"}, {"volume": [1]},
                   {"txns": 42}, {"txns": {"m5": "bad"}}])]
        def response(req, timeout):
            return io.BytesIO(json.dumps(bad + [held]).encode())
        with patch.object(brain.urllib.request, "urlopen", side_effect=response):
            rows = brain.fetch_pairs((), ("held",))
        self.assertEqual([r["pairAddress"] for r in rows], ["original"])

    def test_discovery_and_search_share_deadline(self):
        clock = [0.0]
        calls = []
        def response(req, timeout):
            calls.append((req.full_url, timeout))
            if "token-profiles" in req.full_url:
                clock[0] += 7
                data = [{"chainId": "solana", "tokenAddress": "newmint"}]
            elif "/tokens/v1/" in req.full_url:
                clock[0] += 8
                data = []
            else:
                clock[0] += timeout
                data = {"pairs": []}
            return io.BytesIO(json.dumps(data).encode())
        with patch.object(brain, "FETCH_BUDGET_SECONDS", 20), \
             patch.object(brain.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(brain.time, "sleep", side_effect=lambda n: clock.__setitem__(0, clock[0]+n)), \
             patch.object(brain.urllib.request, "urlopen", side_effect=response):
            brain.fetch_pairs(("meme", "pump"), ())
        self.assertEqual(len(calls), 3)
        self.assertIn("token-profiles", calls[0][0])
        self.assertEqual(calls[-1][1], 5)
        self.assertEqual(clock[0], 20)

    def test_missing_batch_contract_uses_exact_fallback(self):
        held = {"chainId": "solana", "pairAddress": "original",
                "baseToken": {"address": "held"}}
        def response(req, timeout):
            data = [held] if "/token-pairs/v1/solana/held" in req.full_url else []
            return io.BytesIO(json.dumps(data).encode())
        with patch.object(brain.urllib.request, "urlopen", side_effect=response) as http:
            rows = brain.fetch_pairs((), ("held",))
        self.assertEqual([r["pairAddress"] for r in rows], ["original"])
        self.assertTrue(any("/token-pairs/v1/solana/held" in c.args[0].full_url
                            for c in http.call_args_list))


    def test_alternate_batch_pool_does_not_hide_missing_held_pool(self):
        held = {"chainId": "solana", "pairAddress": "original",
                "baseToken": {"address": "held"}}
        alternate = {**held, "pairAddress": "alternate"}
        def response(req, timeout):
            if "/token-pairs/v1/solana/held" in req.full_url:
                data = [held]
            elif "/tokens/v1/solana/held" in req.full_url:
                data = [alternate]
            else:
                data = []
            return io.BytesIO(json.dumps(data).encode())
        with patch.object(brain.urllib.request, "urlopen", side_effect=response):
            rows = brain.fetch_pairs((), ("held",), ("held:original",))
        self.assertEqual({r["pairAddress"] for r in rows}, {"original", "alternate"})


    def test_missing_active_pool_precedes_optional_fallback(self):
        calls = []
        held = {"chainId": "solana", "pairAddress": "original",
                "baseToken": {"address": "held"}}
        def response(req, timeout):
            calls.append(req.full_url)
            data = [held] if "/token-pairs/v1/solana/held" in req.full_url else []
            return io.BytesIO(json.dumps(data).encode())
        with patch.object(brain.urllib.request, "urlopen", side_effect=response):
            rows = brain.fetch_pairs((), ("watch", "held"), ("held:original",))
        self.assertIn("held", [r["baseToken"]["address"] for r in rows])
        self.assertIn("/token-pairs/v1/solana/held", calls[1])


    def test_active_pool_reserved_before_batch_cap(self):
        held = {"chainId": "solana", "pairAddress": "original",
                "baseToken": {"address": "held"}}
        calls = []
        def response(req, timeout):
            calls.append(req.full_url)
            data = [held] if "/tokens/v1/solana/held," in req.full_url else []
            return io.BytesIO(json.dumps(data).encode())
        watches = tuple("watch" + str(i) for i in range(8))
        with patch.object(brain.urllib.request, "urlopen", side_effect=response):
            rows = brain.fetch_pairs((), watches, ("held:original",))
        self.assertEqual(len(calls[0].rsplit("/", 1)[-1].split(",")), 8)
        self.assertIn("held", calls[0].rsplit("/", 1)[-1].split(","))
        self.assertEqual([r["pairAddress"] for r in rows], ["original"])


    def test_isolated_rotation_preserves_discovery_and_active_capacity(self):
        state = {"positions": {"active:pool": {}},
                 "isolated_positions": {"iso%d:pool" % i: {} for i in range(7)},
                 "history": {},
                 "watchlist": {"watch%d:pool" % i: {"ts": 100} for i in range(8)}}
        seen = set()
        for _ in range(4):
            selected = brain.tracking_priority(state, now=100)
            coverage = state["tracking_coverage"]
            self.assertEqual(selected[0], "active")
            self.assertLessEqual(len(selected), 8)
            self.assertEqual(len(coverage["selected_isolated_contracts"]), 2)
            self.assertEqual(len(coverage["selected_watch_contracts"]), 3)
            self.assertTrue(any(a in selected for a in brain.CASE_STUDY_ADDRESSES))
            seen.update(coverage["selected_isolated_contracts"])
        self.assertEqual(seen, {"iso%d" % i for i in range(7)})



class RecurringNamesTests(unittest.TestCase):
    def test_distinct_contracts_and_first_seen(self):
        from reactivation_radar import recurring_names
        def row(address, day, name="SOLMAN", chain="solana"):
            return dict(address=address, observed_at=1000000+day*86400,
                        name=name, chain=chain)
        rows = [row("AbC", 0), row("AbC", 8), row("abc", 10, " solman "),
                row("other", 10, chain="base"), row("early", 2),
                row("late", 30)]
        matches = recurring_names(rows)
        self.assertEqual({(m["previous_address"], m["address"]) for m in matches},
                         {("AbC", "abc"), ("early", "abc")})
        self.assertTrue(all(m["status"] == "RESEARCH_ONLY" for m in matches))

    def test_boundaries_and_invalid_data(self):
        from reactivation_radar import recurring_names
        for gap, expected in [(6, 0), (7, 1), (15, 1), (16, 0)]:
            rows = [dict(chain="solana", address=a, name="Meme",
                         observed_at=1000000+d*86400)
                    for a,d in [("A",0),("B",gap)]]
            rows.append(dict(chain="solana", address="C", name="Meme",
                             observed_at=float("nan")))
            self.assertEqual(len(recurring_names(rows)), expected)

    def test_evm_case_does_not_duplicate_contract(self):
        from reactivation_radar import recurring_names
        rows = [dict(chain="base", address=a, name="Meme", observed_at=t)
                for a,t in [("0xABC",1000000),("0xabc",1864000)]]
        self.assertEqual(recurring_names(rows), [])



class TimeMachineTests(unittest.TestCase):
    def test_stop_before_target(self):
        from brain_time_machine import replay
        self.assertEqual(replay([1, .5, 3])["reason"], "stop")
        self.assertAlmostEqual(replay([1, .5, 3])["net_return"], -.54)

    def test_missing_and_minimum(self):
        from brain_time_machine import summarize
        result = summarize([[1, 2], [1, float("nan")]])
        self.assertEqual(result["unknown"], 1)
        self.assertIsNone(result["mean_net_return"])

    def test_paired_exits(self):
        from brain_time_machine import compare_exits
        a, b = compare_exits([[1, 2, 4, 3]])[0]
        self.assertAlmostEqual(a, .96)
        self.assertAlmostEqual(b, 1.46)
        a, b = compare_exits([[1, 2, .5]])[0]
        self.assertAlmostEqual(a, .96)
        self.assertAlmostEqual(b, .21)


    def test_liquidity_failure_never_realizes_target_or_crash(self):
        from brain_time_machine import liquidity_replay
        for price in (2, .1, .01):
            result = liquidity_replay([1, price], [True, False])
            self.assertEqual(result["reason"], "exit_unresolved")
            self.assertIsNone(result["net_return"])
            self.assertEqual(result["sample"], 1)

    def test_liquidity_replay_executable_and_invalid(self):
        from brain_time_machine import liquidity_replay
        self.assertAlmostEqual(liquidity_replay([1, .01], [True, True])["net_return"], -1.03)
        self.assertIsNone(liquidity_replay([1, 2], [False, True]))
        self.assertIsNone(liquidity_replay([1, 2], [True, None]))
        self.assertIsNone(liquidity_replay([1, 2], [True]))


    def test_staged_liquidity_failed_partial_and_trailing(self):
        from brain_time_machine import staged_liquidity_replay
        failed = staged_liquidity_replay([1, 2, 4], [True, False, True])
        self.assertIsNone(failed["net_return"])
        self.assertEqual(failed["remaining"], 1.0)
        failed = staged_liquidity_replay([1, 2, 4, .01], [True, True, True, False])
        self.assertIsNone(failed["net_return"])
        self.assertEqual(failed["gross_proceeds"], 1.0)
        self.assertEqual(failed["remaining"], .5)

    def test_staged_liquidity_success_and_invalid(self):
        from brain_time_machine import staged_liquidity_replay, staged_replay
        for path in ([1, 2, 4, 3], [1, 2, .5], [1, .01], [1, 2]):
            result = staged_liquidity_replay(path, [True]*len(path))
            self.assertAlmostEqual(result["net_return"], staged_replay(path))
        self.assertIsNone(staged_liquidity_replay([1, 2], [True, None]))
        self.assertIsNone(staged_liquidity_replay([1, 2], [False, True]))


    def test_protected_comparison_retains_unresolved_and_unknown(self):
        from brain_time_machine import compare_exits_protected
        result = compare_exits_protected([
            ([1, 2, 4], [True, True, True], [True, False, True]),
            ([1, .01], [True, False], [True, False]),
            ([1, 2], [True, None], [True, True]),
        ])
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["counts"]["baseline"],
                         dict(resolved=1, blocked=1, unknown=1))
        self.assertEqual(result["counts"]["staged"],
                         dict(resolved=1, blocked=2, unknown=0))
        self.assertEqual(result["paired_resolved"], 0)
        self.assertIsNone(result["mean_delta"])

    def test_protected_comparison_complete_and_empty(self):
        from brain_time_machine import compare_exits_protected
        result = compare_exits_protected([([1, 2, 4, 3], [True]*4, [True]*4)])
        self.assertEqual(result["paired_resolved"], 1)
        self.assertAlmostEqual(result["mean_delta"], .5)
        self.assertIsNone(compare_exits_protected([])["mean_delta"])


    def test_completed_exit_survives_later_missing_price(self):
        from brain_time_machine import replay, liquidity_replay, staged_liquidity_replay
        self.assertEqual(replay([1, 2, None])["reason"], "target")
        self.assertEqual(liquidity_replay([1, 2, None], [True]*3)["sample"], 1)
        self.assertEqual(staged_liquidity_replay([1, .5, None], [True]*3)["reason"], "stop")

    def test_missing_before_exit_is_unknown(self):
        from brain_time_machine import replay, compare_exits_protected
        self.assertIsNone(replay([1, None, 2]))
        result = compare_exits_protected([([1, None, 2], [True]*3, [True]*3)])
        self.assertEqual(result["counts"]["staged"]["unknown"], 1)
        self.assertIsNone(result["mean_delta"])

    def test_partial_proceeds_survive_missing_quote(self):
        from brain_time_machine import staged_liquidity_replay, compare_exits
        result = staged_liquidity_replay([1, 2, None], [True]*3)
        self.assertEqual(result["reason"], "quote_unknown")
        self.assertEqual(result["gross_proceeds"], 1.0)
        self.assertEqual(result["remaining"], .5)
        self.assertIsNone(result["net_return"])
        self.assertEqual(compare_exits([[1, 2, None]]), [])


    def test_liquidity_unknown_after_completed_exit_is_irrelevant(self):
        from brain_time_machine import liquidity_replay, staged_liquidity_replay
        baseline = liquidity_replay([1, 2, 3], [True, True, None])
        self.assertAlmostEqual(baseline["net_return"], .96)
        staged = staged_liquidity_replay([1, .5, 3], [True, True, None])
        self.assertAlmostEqual(staged["net_return"], -.54)
        self.assertEqual(staged["remaining"], 0)

    def test_unknown_liquidity_on_non_execution_sample(self):
        from brain_time_machine import staged_liquidity_replay
        result = staged_liquidity_replay([1, 1.2, 2, 4, 3],
                                         [True, None, True, None, True])
        self.assertAlmostEqual(result["net_return"], 1.46)

    def test_unknown_liquidity_after_partial_preserves_proceeds(self):
        from brain_time_machine import compare_exits_protected
        result = compare_exits_protected([
            ([1, 2, 4, 3], [True]*4, [True, True, True, None])
        ])
        staged = result["rows"][0]["staged"]
        self.assertEqual(staged["reason"], "quote_unknown")
        self.assertEqual(staged["gross_proceeds"], 1.0)
        self.assertEqual(staged["remaining"], .5)
        self.assertIsNone(staged["net_return"])
        self.assertEqual(result["counts"]["staged"]["unknown"], 1)
        self.assertIsNone(result["mean_delta"])


if __name__ == "__main__":
    unittest.main()
