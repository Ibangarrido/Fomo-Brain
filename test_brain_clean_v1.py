import unittest
from unittest.mock import patch
import brain_clean_v1 as brain


def sample(cap, ts, key="mint:pool", price=None):
    return {"key": key, "address": "mint", "pool": "pool", "symbol": "TEST",
            "cap": float(cap), "price": float(price if price is not None else cap / 100000),
            "liquidity": 15000, "volume1h": 12000, "buys5m": 16,
            "sells5m": 10, "age_seconds": 3600, "ts": ts}


class CleanPaperTests(unittest.TestCase):
    def test_exact_obsolete_slingoor_isolation_preserves_ledger_and_is_idempotent(self):
        key = next(iter(brain.PAPER_ISOLATE_EXACT_KEYS))
        state = brain.new_state()
        state["cash"] = 9.6189
        state["positions"][key] = {"key": key, "symbol": "SLINGOOR",
                                   "cost": 10.0, "entry_price": 0.0001336}
        original_closed = list(state["closed"])
        original_cash = state["cash"]
        brain.isolate_authorized_paper_positions(state)
        self.assertNotIn(key, state["positions"])
        self.assertIn(key, state["isolated_positions"])
        isolated = state["isolated_positions"][key]
        self.assertEqual(isolated["isolation_status"], "UNPRICED_NOT_SOLD")
        self.assertEqual(isolated["route_status"], "UNVERIFIED")
        self.assertIsNone(isolated["realizable_value_eur"])
        self.assertEqual(state["cash"], original_cash)
        self.assertEqual(state["closed"], original_closed)
        first_isolated_at = isolated["isolated_at"]
        brain.isolate_authorized_paper_positions(state)
        self.assertEqual(state["isolated_positions"][key]["isolated_at"], first_isolated_at)
        self.assertEqual(len(state["isolated_positions"]), 1)

    def test_isolated_quote_rejects_stale_and_future_observations(self):
        state = brain.new_state()
        state["isolated_positions"] = {"mint:pool": {"key": "mint:pool", "symbol": "MARVIN"}}
        sample = {"key": "mint:pool", "address": "mint", "pool": "pool",
                  "symbol": "MARVIN", "price": 0.00001, "cap": 50000,
                  "liquidity": 1000, "volume1h": 0, "buys5m": 0,
                  "sells5m": 0, "age_seconds": 3600, "ts": 1000}
        brain.step(state, [sample], now=1000 + brain.MAX_AGE_SECONDS + 1)
        audit = state["isolated_positions"]["mint:pool"]["monitoring_audit"]
        self.assertEqual(audit["quote_status"], "STALE_FUTURE_OUT_OF_ORDER_OR_UNTIMED")
        self.assertNotIn("price_usd", audit)
        sample["ts"] = 3000
        brain.step(state, [sample], now=2000)
        self.assertNotIn("price_usd", audit)
        sample["ts"] = 2000
        brain.step(state, [sample], now=2000)
        self.assertEqual(audit["price_usd"], 0.00001)
        sample["ts"] = 1999
        brain.step(state, [sample], now=2000)
        self.assertEqual(audit["last_observed_ts"], 2000)

    def test_authorized_isolation_preserves_cash_and_is_idempotent(self):
        state = brain.new_state()
        state["cash"] = 33.9529
        for symbol in ("MARVIN", "REGRET", "paws"):
            key = symbol.lower() + ":pool"
            state["positions"][key] = {"key": key, "symbol": symbol,
                                       "cost": 10, "units": 100}
        before_closed = list(state["closed"])
        self.assertEqual(brain.isolate_authorized_paper_positions(state), 3)
        self.assertEqual(state["positions"], {})
        self.assertEqual(state["cash"], 33.9529)
        self.assertEqual(state["closed"], before_closed)
        self.assertEqual(brain.isolate_authorized_paper_positions(state), 3)
        self.assertEqual(len(state["isolated_positions"]), 3)
        self.assertTrue(all(p["realizable_value_eur"] is None
                            for p in state["isolated_positions"].values()))

    def test_isolated_holding_keeps_exact_pool_and_quote_monitoring(self):
        state = brain.new_state()
        state["cash"] = 33.9529
        key = "mint:originalpool"
        state["positions"][key] = {"key": key, "symbol": "MARVIN",
                                    "cost": 10, "units": 100}
        brain.isolate_authorized_paper_positions(state)
        self.assertIn("mint", brain.tracking_priority(state, now=10000))
        pool_a = {"baseToken": {"address": "mint"}, "pairAddress": "originalpool",
                  "liquidity": {"usd": 2000}}
        pool_b = {"baseToken": {"address": "mint"}, "pairAddress": "newpool",
                  "liquidity": {"usd": 15000}}
        selected = brain.select_pairs([pool_a, pool_b],
                                       {**state["isolated_positions"], **state["positions"]})
        self.assertEqual({x["pairAddress"] for x in selected},
                         {"originalpool", "newpool"})
        q = sample(1900, 10000, key=key, price=0.00000194)
        q["address"], q["pool"], q["symbol"] = "mint", "originalpool", "MARVIN"
        q["liquidity"] = 2000
        brain.step(state, [q], now=10000)
        audit = state["isolated_positions"][key]["monitoring_audit"]
        self.assertEqual(audit["quote_status"], "OBSERVED_INDICATIVE_NOT_EXECUTABLE")
        self.assertEqual(audit["liquidity_usd"], 2000)
        self.assertEqual(state["cash"], 33.9529)
        self.assertEqual(state["closed"], [])
        self.assertEqual(state["positions"], {})
        self.assertIsNone(state["isolated_positions"][key]["realizable_value_eur"])

    def test_isolated_assets_prevent_false_total_equity(self):
        state = brain.new_state()
        state["isolated_positions"] = {"mint:pool": {
            "symbol": "MARVIN", "realizable_value_eur": None}}
        report = {"equity_eur": 32.5327, "equity_note": "indicative"}
        brain.mask_unrealizable_total_equity(report, state)
        self.assertIsNone(report["equity_eur"])
        self.assertEqual(report["active_book_indicative_eur"], 32.5327)
        self.assertIn("TOTAL_UNKNOWN", report["equity_note"])
        control_report = {"equity_eur": 100.0}
        brain.mask_unrealizable_total_equity(control_report, brain.new_state())
        self.assertEqual(control_report["equity_eur"], 100.0)

    def test_isolated_missing_quote_remains_unknown_not_zero(self):
        state = brain.new_state()
        state["positions"]["mint:pool"] = {"key": "mint:pool", "symbol": "paws",
                                              "cost": 10, "units": 100}
        brain.isolate_authorized_paper_positions(state)
        brain.step(state, [], now=10000)
        self.assertEqual(state["isolated_positions"]["mint:pool"]
                         ["monitoring_audit"]["quote_status"], "MISSING_OR_INVALID")
        self.assertEqual(state["cash"], 100)
        self.assertEqual(state["closed"], [])

    def test_isolation_skips_ambiguous_ticker(self):
        state = brain.new_state()
        for suffix in ("one", "two"):
            state["positions"][suffix + ":pool"] = {
                "key": suffix + ":pool", "symbol": "MARVIN", "cost": 10}
        self.assertEqual(brain.isolate_authorized_paper_positions(state), 0)
        self.assertEqual(len(state["positions"]), 2)

    def test_user_muskx_veto_across_pools_and_symbols(self):
        for pool in ("one", "two"):
            state = brain.new_state()
            for i, cap in enumerate([60000, 42000, 45000, 50000]):
                row = sample(cap, 1000 + i * 60)
                row.update(address=next(iter(brain.USER_EXCLUDED_MINTS)),
                           key=next(iter(brain.USER_EXCLUDED_MINTS)) + ":" + pool,
                           pool=pool, symbol="RENAMED")
                report = brain.step(state, [row], row["ts"])
            self.assertEqual(report["counts"].get("user_excluded_muskx"), 1)
            self.assertEqual(state["cash"], 100)
            self.assertFalse(state["positions"])

    def test_mechanical_run_then_valid_dip_is_blocked_after_restore(self):
        import json
        state = brain.new_state()
        caps = [40000, 43000, 46000, 49000, 52000, 55000, 58000, 60000,
                42000, 45000, 50000]
        for i, cap in enumerate(caps):
            ts = 1000 + i * 30
            report = brain.step(state, [sample(cap, ts)], ts)
            state = json.loads(json.dumps(state))
        self.assertEqual(report["counts"].get("mechanical_staircase_risk"), 1)
        self.assertEqual(state["cash"], 100)
        self.assertFalse(state["positions"])

    def test_mechanical_detector_requires_independent_matching_quotes(self):
        rows = [sample(40000 + i * 3000, 1000 + i * 30) for i in range(8)]
        self.assertTrue(brain.mechanical_staircase_risk(rows))
        rows[-1]["price"] = rows[0]["price"]
        self.assertFalse(brain.mechanical_staircase_risk(rows))
        rows[-1]["price"] = rows[-1]["cap"] / 100000
        rows[-1]["key"] = "other:pool"
        self.assertFalse(brain.mechanical_staircase_risk(rows))
        rows[-1]["key"] = "mint:pool"
        rows[-1]["ts"] = rows[-2]["ts"]
        self.assertFalse(brain.mechanical_staircase_risk(rows))

    def test_shadow_provenance_uses_pr_head_not_github_merge_sha(self):
        import os
        with patch.dict(os.environ, {
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_SHA": "merge-commit",
            "CLEAN_SHADOW_HEAD_SHA": "checked-out-head",
        }, clear=True):
            self.assertEqual(brain.execution_sha(), "checked-out-head")
        with patch.dict(os.environ, {
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_SHA": "main-commit",
            "CLEAN_SHADOW_HEAD_SHA": "must-not-override-main",
        }, clear=True):
            self.assertEqual(brain.execution_sha(), "main-commit")
        with patch.dict(os.environ, {
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_SHA": "merge-commit",
        }, clear=True):
            self.assertEqual(brain.execution_sha(), "merge-commit")

    def test_shadow_three_step_recovery_does_not_change_paper_entry(self):
        state = brain.new_state()
        # A higher intermediate quote, then a dip and final bounce:
        # ESCALERA accepts the last two rising quotes; the shadow rule
        # would require three consecutive rising quotes.
        for cap, ts in [(60000, 1000), (42000, 1060), (51000, 1120),
                        (45000, 1180), (50000, 1240)]:
            report = brain.step(state, [sample(cap, ts)], ts)
        self.assertEqual(report["counts"].get("paper_entry"), 1)
        self.assertEqual(report["counts"].get("shadow_three_step_would_block"), 1)
        self.assertEqual(report["counts"].get("shadow_three_step_pass", 0), 0)
        self.assertEqual(state["cash"], 90)

    def test_shadow_counterfactual_is_pure_and_requires_three_rising_quotes(self):
        history = [sample(c, 1000 + i * 60) for i, c in
                   enumerate([60000, 42000, 45000, 50000])]
        import copy
        before = copy.deepcopy(history)
        self.assertTrue(brain.shadow_three_step_recovery(history))
        history[-2]["price"] = history[-3]["price"] * 0.99
        self.assertFalse(brain.shadow_three_step_recovery(history))
        self.assertNotEqual(history, before)
        self.assertFalse(brain.shadow_three_step_recovery(history[:2]))

    def test_recent_major_collapse_blocks_dead_cat_staircase(self):
        state = brain.new_state()
        # Real failure shape: an earlier ~400k peak preceded a 40-60k
        # local staircase, then a >95% simulated loss on PILLSEY.
        for cap, ts in [(397721, 500), (60000, 1000), (42000, 1060),
                        (45000, 1120), (50000, 1180)]:
            report = brain.step(state, [sample(cap, ts)], ts)
        self.assertEqual(report["counts"].get("recent_crash_risk"), 1)
        self.assertEqual(state["cash"], 100)
        self.assertEqual(state["positions"], {})
        self.assertEqual(brain.staircase(state["history"]["mint:pool"][-4:])[0], True)

    def test_old_peak_outside_crash_window_does_not_block_staircase(self):
        state = brain.new_state()
        for cap, ts in [(397721, 100), (60000, 3000), (42000, 3060),
                        (45000, 3120), (50000, 3180)]:
            report = brain.step(state, [sample(cap, ts)], ts)
        self.assertEqual(report["counts"].get("paper_entry"), 1)
        self.assertEqual(state["cash"], 90)

    def test_lumi_variants_share_one_slot_across_restored_runs(self):
        import json
        state = brain.new_state()
        for i, cap in enumerate([60000, 42000, 45000, 50000]):
            now = 1000 + i * 60
            rows = []
            for mint, symbol in (("first", "LUMI"), ("second", "Lumi"),
                                 ("third", " $ＬＵＭＩ "), ("other", "OTHER")):
                row = sample(cap, now, key=mint + ":pool")
                row.update(address=mint, symbol=symbol)
                rows.append(row)
            report = brain.step(state, rows, now)
            state = json.loads(json.dumps(state))
        self.assertEqual(set(state["positions"]), {"first:pool", "other:pool"})
        self.assertEqual(state["cash"], 80)
        self.assertEqual(report["counts"]["same_symbol_exposure_open"], 2)
        # The restriction also holds in a later independent poll after restore.
        row = sample(51000, 1240, key="second:pool")
        row.update(address="second", symbol="lumi")
        report = brain.step(state, [row], 1240)
        self.assertEqual(report["counts"].get("same_symbol_exposure_open"), 1)
        self.assertEqual(state["cash"], 80)

    def test_closed_symbol_does_not_blacklist_other_contract(self):
        state = brain.new_state()
        state["closed"] = [{"key": "old:pool", "symbol": "LUMI"}]
        for i, cap in enumerate([60000, 42000, 45000, 50000]):
            now = 1000 + i * 60
            row = sample(cap, now, key="new:pool")
            row.update(address="new", symbol="Lumi")
            report = brain.step(state, [row], now)
        self.assertEqual(report["counts"].get("paper_entry"), 1)
        self.assertEqual(state["closed"], [{"key": "old:pool", "symbol": "LUMI"}])

    def test_tracking_preserves_positions_and_deduplicates_before_limit(self):
        state = brain.new_state()
        state["positions"] = {"held:pool": {}}
        for i in range(12):
            s = sample(60000, 1000 + i, key="old:pool" + str(i))
            s["address"] = "old"
            s["age_seconds"] = 10 * 86400
            state["history"][s["key"]] = [s]
        fresh = sample(60000, 2000, key="fresh:pool")
        fresh["address"] = "fresh"
        state["history"][fresh["key"]] = [fresh]
        priority = brain.tracking_priority(state)
        self.assertEqual(priority[:2], ["held", "fresh"])
        self.assertNotIn("old", priority)
        self.assertEqual(len(priority), len(set(priority)))

    def test_restored_open_position_survives_main_and_records_provenance(self):
        import tempfile, os, json
        state = brain.new_state()
        state["cash"] = 90
        state["positions"]["held:pool"] = {"key": "held:pool", "units": 9.9,
                                                "entry_price": 1, "cost": 10}
        state["last_run"] = {"id": "prior", "completed_at": brain.utcnow()}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            brain.save_json(path, state)
            restored = brain.load_state(path)
            with patch.object(brain, "STATE_FILE", path), \
                 patch.object(brain, "REPORT_FILE", os.path.join(tmp, "report.json")), \
                 patch.object(brain, "POLL_CYCLES", 1), \
                 patch.object(brain, "fetch_pairs", return_value=[]), \
                 patch.object(brain, "load_state", return_value=restored), \
                 patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_run", "GITHUB_SHA": "exact"}):
                brain.main()
            with open(path) as handle:
                saved = json.load(handle)
            with open(os.path.join(tmp, "report.json")) as handle:
                report = json.load(handle)
        self.assertEqual(saved["cash"], 90)
        self.assertIn("held:pool", saved["positions"])
        self.assertEqual(report["previous_run"]["id"], "prior")
        self.assertEqual(saved["last_run"]["event"], "workflow_run")
        self.assertIsNone(report["equity_eur"])

    def test_fetch_budget_stops_search_without_losing_held_quote(self):
        import io, json
        payload = [{"chainId": "solana", "pairAddress": "pool",
                    "baseToken": {"address": "held", "symbol": "HELD"}}]
        clock = iter([0, 0, 1, 46])
        with patch("brain_clean_v1.time.monotonic", side_effect=lambda: next(clock)), \
             patch("brain_clean_v1.discover_recent_addresses", return_value=[]), \
             patch("brain_clean_v1.time.sleep"), \
             patch("brain_clean_v1.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as http:
            pairs = brain.fetch_pairs(queries=("meme",), tracked_addresses=("held",))
        self.assertEqual(len(pairs), 1)
        self.assertEqual(http.call_count, 1)

    def test_recent_profile_source_is_attributed_without_changing_trade_gates(self):
        import io
        import json
        payload = [{"chainId": "solana", "pairAddress": "pool",
                    "baseToken": {"address": "newmint", "symbol": "TEST"},
                    "priceUsd": "1", "marketCap": 60000, "liquidity": {"usd": 100},
                    "pairCreatedAt": 1000000}]
        with patch("brain_clean_v1.discover_recent_addresses", return_value=["newmint"]):
            with patch("brain_clean_v1.urllib.request.urlopen",
                       side_effect=lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode())):
                with patch("brain_clean_v1.time.sleep"):
                    pairs = brain.fetch_pairs(queries=(), tracked_addresses=())
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["_clean_source"], "recent_profile")
        self.assertEqual(brain.gate(brain.sample(pairs[0], 4000)), "low_liquidity")

    def test_recent_discovery_keeps_only_bounded_solana_addresses(self):
        import io
        import json
        payload = [{"chainId": "ethereum", "tokenAddress": "wrong"},
                   {"chainId": "solana", "tokenAddress": "mintA"},
                   {"chainId": "solana", "tokenAddress": "mintA"},
                   {"chainId": "solana", "tokenAddress": "mintB"}]
        with patch("brain_clean_v1.urllib.request.urlopen",
                   return_value=io.BytesIO(json.dumps(payload).encode())):
            self.assertEqual(brain.discover_recent_addresses(limit=1), ["mintA"])

    def test_audit_quarantines_extreme_quote_and_preserves_cash(self):
        state = brain.new_state()
        brain.step(state, [sample(60000, 1000)], 1000)
        report = brain.step(state, [sample(60000000, 1920)], 1920)
        self.assertEqual(state["outcomes"], [])
        self.assertEqual(report["counts"]["outcome_quote_anomaly"], 1)
        brain.step(state, [sample(90000, 1980)], 1980)
        self.assertEqual(state["outcomes"], [])
        self.assertEqual(state["cash"], 100)

    def test_audit_ignores_illiquid_baseline(self):
        state = brain.new_state()
        thin = sample(60000, 1000)
        thin["liquidity"] = 10
        brain.step(state, [thin], 1000)
        self.assertEqual(state["watchlist"], {})
        brain.step(state, [sample(90000, 1920)], 1920)
        self.assertEqual(state["outcomes"], [])

    def test_audit_records_sampled_peak_and_contract_count(self):
        state = brain.new_state()
        for key in ("mint:pool", "mint:other"):
            for cap, ts in ((60000, 1000), (90000, 1500), (80000, 1920)):
                brain.step(state, [sample(cap, ts, key=key)], ts)
        report = brain.step(state, [], 1921)
        self.assertEqual(report["validated_outcomes_v2"], 2)
        self.assertEqual(report["validated_rally_contracts_v2"], 1)
        self.assertEqual(state["outcomes"][0]["sampled_peak_pct"], 50)
        self.assertEqual(state["outcomes"][0]["baseline_ts"], 1000)

    def test_legacy_audit_is_preserved_but_not_validated(self):
        state = brain.new_state()
        old = {"key": "mint:pool", "label": "rally_25pct", "return_pct": 100897}
        state["outcomes"] = [old.copy()]
        state["watchlist"]["mint:pool"] = {"price": .001, "ts": 1000, "reason": "low_liquidity"}
        report = brain.step(state, [sample(90000, 1920)], 1920)
        self.assertEqual(state["outcomes"], [old])
        self.assertEqual(report["legacy_outcomes_unvalidated"], 1)
        self.assertEqual(report["validated_outcomes_v2"], 0)

    def test_monitor_loop_stops_with_room_to_save_before_timeout(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as folder:
            state_path = os.path.join(folder, "state.json")
            report_path = os.path.join(folder, "report.json")
            with patch.object(brain, "STATE_FILE", state_path), \
                 patch.object(brain, "REPORT_FILE", report_path), \
                 patch.object(brain, "load_state", return_value=brain.new_state()), \
                 patch.object(brain, "fetch_pairs", return_value=[]) as fetch, \
                 patch.object(brain.time, "monotonic", side_effect=[0, 620, 621]), \
                 patch.object(brain.time, "sleep"):
                brain.main()
            self.assertEqual(fetch.call_count, 1)
            self.assertTrue(os.path.exists(report_path))

    def test_watch_rotation_survives_serialization_and_failed_quotes(self):
        import json
        state = brain.new_state()
        state["positions"] = {"held:pool": {}}
        for token in ("a", "b", "c", "d", "e"):
            state["watchlist"][token + ":pool"] = {"ts": 1000, "price": 1}
        selected = set()
        for _ in range(3):
            requested = brain.tracking_priority(state, now=2000)
            self.assertEqual(requested[0], "held")
            self.assertLessEqual(len(requested), 8)
            selected.update(state["tracking_coverage"]["selected_watch_contracts"])
            # No quotes returned: cursor still advances and survives restoration.
            state = json.loads(json.dumps(state))
        self.assertEqual(selected, {"a", "b", "c", "d", "e"})

    def test_watch_reservations_survive_signal_saturation(self):
        state = brain.new_state()
        for i in range(20):
            row = sample(60000, 1000 + i, key=f"signal{i}:pool")
            row["address"] = f"signal{i}"
            state["history"][row["key"]] = [row]
        state["watchlist"] = {"rejected1:pool": {"ts": 1000},
                              "rejected2:pool": {"ts": 1000},
                              "stale:pool": {"ts": -90000},
                              "bad:pool": {"ts": 1000, "anomaly_seen": True}}
        selected = brain.tracking_priority(state, now=2000)
        self.assertIn("rejected1", selected)
        self.assertIn("rejected2", selected)
        self.assertNotIn("stale", selected)
        self.assertNotIn("bad", selected)
        self.assertEqual(len(selected), 8)


    def test_tracking_431_saturated_ledger_rotates_all_60_watches_and_15_isolated(self):
        import copy
        import json
        state = brain.new_state()
        state["cash"] = 83.1234
        state["positions"] = {f"active{i}:pool": {"cost": 10} for i in range(3)}
        state["isolated_positions"] = {f"isolated{i:02}:pool": {"cost": 10}
                                        for i in range(15)}
        state["closed"] = [{"key": "historical:pool", "pnl_eur": -2}]
        state["watchlist"] = {f"watch{i:02}:pool": {"ts": 1000, "price": 1}
                              for i in range(60)}
        baseline = copy.deepcopy(state)
        seen_watch, seen_isolated = set(), set()
        for poll in range(15):
            requested = brain.tracking_priority(state, now=2000)
            coverage = state["tracking_coverage"]
            self.assertEqual(requested[:3], ["active0", "active1", "active2"])
            self.assertEqual(len(requested), 8)
            self.assertEqual(len(set(requested)), 8)
            self.assertEqual(len(coverage["selected_watch_contracts"]), 4)
            self.assertEqual(len(coverage["selected_isolated_contracts"]), 1)
            self.assertEqual(coverage["watch_cursor"], ((poll + 1) * 4) % 60)
            self.assertEqual(coverage["isolated_cursor"], (poll + 1) % 15)
            seen_watch.update(coverage["selected_watch_contracts"])
            seen_isolated.update(coverage["selected_isolated_contracts"])
            state = json.loads(json.dumps(state))  # restart, no quote required
        self.assertEqual(seen_watch, {f"watch{i:02}" for i in range(60)})
        self.assertEqual(seen_isolated, {f"isolated{i:02}" for i in range(15)})
        for key in baseline:
            self.assertEqual(state[key], baseline[key], key)

    def test_tracking_431_cursors_independent_and_legacy_state(self):
        state = brain.new_state()
        state["positions"] = {f"a{i}:pool": {} for i in range(3)}
        state["watch_cursor"] = 3
        state["watchlist"] = {f"w{i}:pool": {"ts": 1000} for i in range(7)}
        state["isolated_positions"] = {f"i{i}:pool": {} for i in range(3)}
        brain.tracking_priority(state, now=2000)
        self.assertEqual(state["tracking_coverage"]["selected_watch_contracts"],
                         ["w3", "w4", "w5", "w6"])
        self.assertEqual(state["tracking_coverage"]["selected_isolated_contracts"], ["i0"])
        self.assertEqual(state["watch_cursor"], 0)
        self.assertEqual(state["isolated_cursor"], 1)
        state["watchlist"] = {}
        brain.tracking_priority(state, now=2000)
        self.assertEqual(state["tracking_coverage"]["selected_isolated_contracts"], ["i1"])
        self.assertEqual(state["isolated_cursor"], 2)

    def test_tracking_431_deduplicates_mints_and_excludes_invalid_watches(self):
        state = brain.new_state()
        state["positions"] = {"held:a": {}, "held:b": {}}
        state["isolated_positions"] = {"held:c": {}, "isolated:a": {}, "isolated:b": {}}
        state["watchlist"] = {"held:x": {"ts": 1000}, "isolated:x": {"ts": 1000},
                              "watch:a": {"ts": 1000}, "watch:b": {"ts": 1000},
                              "future:a": {"ts": 3000}, "expired:a": {"ts": -90000},
                              "anomaly:a": {"ts": 1000, "anomaly_seen": True}}
        requested = brain.tracking_priority(state, now=2000)
        coverage = state["tracking_coverage"]
        self.assertEqual(coverage["selected_active_contracts"], ["held"])
        self.assertEqual(coverage["selected_isolated_contracts"], ["isolated"])
        self.assertEqual(coverage["selected_watch_contracts"], ["watch"])
        self.assertEqual(coverage["pending_isolated_contracts"], 1)
        self.assertEqual(coverage["pending_watch_contracts"], 1)
        self.assertNotIn("future", requested)
        self.assertNotIn("expired", requested)
        self.assertNotIn("anomaly", requested)
        self.assertEqual(len(requested), len(set(requested)))

    def test_tracking_431_empty_groups_and_active_overflow(self):
        state = brain.new_state()
        state["watch_cursor"], state["isolated_cursor"] = 3, 5
        self.assertLessEqual(len(brain.tracking_priority(state, now=2000)), 8)
        self.assertEqual(state["watch_cursor"], 0)
        self.assertEqual(state["isolated_cursor"], 0)
        state["positions"] = {f"a{i}:pool": {} for i in range(9)}
        state["watchlist"] = {"watch:pool": {"ts": 1000}}
        state["isolated_positions"] = {"iso:pool": {}}
        requested = brain.tracking_priority(state, now=2000)
        self.assertEqual(requested, [f"a{i}" for i in range(8)])
        self.assertEqual(state["tracking_coverage"]["unrequested_active_contracts"], ["a8"])
        self.assertEqual(state["tracking_coverage"]["selected_watch_contracts"], [])
        self.assertEqual(state["tracking_coverage"]["selected_isolated_contracts"], [])


    def test_tracking_431_run276_shape_reuses_three_empty_active_slots(self):
        import copy
        import json
        state = brain.new_state()
        state["cash"] = 113.56256604458623
        state["isolated_positions"] = {f"i{i:02}:pool": {"cost": 10} for i in range(15)}
        state["watchlist"] = {f"w{i:02}:pool": {"ts": 1000} for i in range(60)}
        state["watch_cursor"] = 0
        baseline = copy.deepcopy(state)
        seen_watch, seen_isolated = set(), []
        for poll in range(15):
            requested = brain.tracking_priority(state, now=2000)
            coverage = state["tracking_coverage"]
            self.assertEqual(len(requested), 8)
            self.assertEqual(coverage["allocation"],
                             {"radar": 7, "active": 0, "isolated": 1,
                              "signals": 0, "cases": 0, "unused": 0})
            self.assertEqual(coverage["watch_cursor"], ((poll + 1) * 7) % 60)
            self.assertEqual(coverage["isolated_cursor"], (poll + 1) % 15)
            seen_watch.update(coverage["selected_watch_contracts"])
            seen_isolated.extend(coverage["selected_isolated_contracts"])
            state = json.loads(json.dumps(state))
        self.assertEqual(seen_watch, {f"w{i:02}" for i in range(60)})
        self.assertEqual(len(seen_isolated), 15)
        self.assertEqual(len(set(seen_isolated)), 15)
        for key in baseline:
            if key != "watch_cursor":
                self.assertEqual(state[key], baseline[key], key)

    def test_tracking_431_reallocates_missing_isolated_slot_and_declares_spares(self):
        state = brain.new_state()
        state["positions"] = {f"a{i}:pool": {} for i in range(3)}
        state["watchlist"] = {f"w{i}:pool": {"ts": 1000} for i in range(10)}
        brain.tracking_priority(state, now=2000)
        self.assertEqual(state["tracking_coverage"]["allocation"],
                         {"radar": 5, "active": 3, "isolated": 0,
                          "signals": 0, "cases": 0, "unused": 0})
        state["watchlist"] = {"w0:pool": {"ts": 1000}}
        state["history"] = {"sig:pool": [{**sample(60000, 1500, key="sig:pool"),
                                           "address": "sig"}]}
        requested = brain.tracking_priority(state, now=2000)
        coverage = state["tracking_coverage"]
        self.assertEqual(coverage["allocation"],
                         {"radar": 1, "active": 3, "isolated": 0,
                          "signals": 1, "cases": 2, "unused": 1})
        self.assertEqual(coverage["selected_signal_contracts"], ["sig"])
        self.assertEqual(coverage["selected_case_study_contracts"], list(brain.CASE_STUDY_ADDRESSES))
        self.assertEqual(sum(coverage["allocation"].values()), 8)
        self.assertEqual(len(requested), 7)

    def test_tracking_431_normalizes_old_cursors_after_bucket_resize(self):
        state = brain.new_state()
        state["positions"] = {f"a{i}:pool": {} for i in range(3)}
        state["watchlist"] = {f"w{i}:pool": {"ts": 1000} for i in range(5)}
        state["isolated_positions"] = {f"i{i}:pool": {} for i in range(2)}
        state["watch_cursor"], state["isolated_cursor"] = 126, 313
        brain.tracking_priority(state, now=2000)
        self.assertEqual(state["tracking_coverage"]["selected_watch_contracts"],
                         ["w1", "w2", "w3", "w4"])
        self.assertEqual(state["tracking_coverage"]["selected_isolated_contracts"], ["i1"])
        self.assertEqual(state["watch_cursor"], 0)
        self.assertEqual(state["isolated_cursor"], 0)
        state["watchlist"].pop("w4:pool")
        state["isolated_positions"].pop("i1:pool")
        brain.tracking_priority(state, now=2000)
        self.assertLess(state["watch_cursor"], len(state["watchlist"]))
        self.assertLess(state["isolated_cursor"], len(state["isolated_positions"]))


    def test_tracking_431_persists_bounded_per_poll_allocation_journal(self):
        import json
        state = brain.new_state()
        state["watchlist"] = {f"w{i:02}:pool": {"ts": 1000} for i in range(60)}
        state["isolated_positions"] = {f"i{i:02}:pool": {} for i in range(15)}
        for poll in range(70):
            brain.tracking_priority(state, now=2000 + poll)
            state = json.loads(json.dumps(state))
        history = state["tracking_coverage"]["allocation_history"]
        self.assertEqual(len(history), 64)
        self.assertEqual(history[0]["ts"], 2006)
        self.assertEqual(history[-1]["ts"], 2069)
        self.assertEqual(history[-1]["requested_contracts"],
                         state["tracking_coverage"]["requested_contracts"])
        self.assertEqual(history[-1]["allocation"]["radar"], 7)
        self.assertEqual(history[-1]["allocation"]["isolated"], 1)
        self.assertNotIn("allocation_history", history[-1])

    def test_pool_selection_keeps_exact_holding_and_liquid_discovery_pool(self):
        def pair(token, pool, liquidity):
            return {"baseToken": {"address": token}, "pairAddress": pool,
                    "liquidity": {"usd": liquidity}}
        raw = [pair("held", "original", 10), pair("held", "liquid", 50000),
               pair("new", "thin", 10), pair("new", "best", 20000)]
        selected = brain.select_pairs(raw, {"held:original": {}})
        self.assertEqual({p["pairAddress"] for p in selected}, {"original", "liquid", "best"})

    def test_learning_summary_uses_validated_contracts_and_preserves_ledger(self):
        import copy
        state = brain.new_state()
        state["outcomes"] = [
            {"key": "mint:one", "reason": "waiting", "audit_version": 2, "label": "rally_25pct"},
            {"key": "mint:two", "reason": "waiting", "audit_version": 2, "label": "rally_25pct"},
            {"key": "legacy:pool", "reason": "waiting", "label": "rally_25pct"}]
        state["closed"] = [{"pnl_eur": -9}, {"pnl_eur": 2}]
        before = copy.deepcopy(state)
        report = brain.learning_summary(state)
        self.assertEqual(report["by_rejection_reason"]["waiting"]["rally_contracts"], 1)
        self.assertEqual(report["by_rejection_reason"]["waiting"]["observations"], 2)
        self.assertEqual(report["realized_paper_pnl_eur"], -7)
        self.assertFalse(report["automatic_rule_changes"])
        self.assertEqual(state, before)

    def test_new_ledger_has_100_eur_and_no_legacy(self):
        state = brain.new_state()
        self.assertEqual(state["cash"], 100)
        self.assertEqual(state["positions"], {})
        self.assertNotIn("m4", state)

    def test_twelve_percent_shadow_signal_does_not_enter_control(self):
        state = brain.new_state()
        for i, cap in enumerate([60000, 51600, 54000, 58000]):
            ts = 1000 + i * 60
            result = brain.step(state, [sample(cap, ts)], ts)
        history = state["history"]["mint:pool"]
        self.assertFalse(brain.staircase(history)[0])
        self.assertTrue(brain.staircase(history, min_pullback=0.12)[0])
        self.assertEqual(result["counts"].get("shadow_12pct_extra_signal"), 1)
        self.assertNotIn("paper_entry", result["counts"])
        self.assertEqual(state["cash"], 100)
        self.assertEqual(state["positions"], {})

    def test_staircase_requires_independent_recovery(self):
        series = [sample(c, 1000 + i * 60) for i, c in
                  enumerate([60000, 42000, 45000, 50000])]
        self.assertEqual(brain.staircase(series), (True, "staircase_confirmed"))
        self.assertFalse(brain.staircase(series[:3])[0])

    def test_entry_only_after_confirmed_pattern(self):
        state = brain.new_state()
        base = 1000
        for i, cap in enumerate([60000, 42000, 45000, 50000]):
            report = brain.step(state, [sample(cap, base + i * 60)], base + i * 60)
        self.assertEqual(report["counts"].get("paper_entry"), 1)
        self.assertEqual(state["cash"], 90)
        self.assertEqual(len(state["positions"]), 1)

    def test_old_pattern_cannot_trigger_fast_entry(self):
        series = [sample(c, t) for c, t in
                  zip([60000, 42000, 45000, 50000], [1000, 1100, 1200, 2000])]
        self.assertFalse(brain.staircase(series)[0])

    def test_pr_ci_covers_shadow_and_artifact_audit_changes(self):
        from pathlib import Path
        workflow = Path(".github/workflows/brain_clean_v1_ci.yml").read_text(encoding="utf-8")
        pr_section = workflow.split("  pull_request:", 1)[1].split("  push:", 1)[0]
        for changed_path in ("clean_v1_shadow.py", "test_clean_v1_shadow.py",
                             "clean_v1_artifact_audit.py",
                             "test_clean_v1_artifact_audit.py",
                             ".github/workflows/brain_clean_v1_ci.yml"):
            self.assertIn("'" + changed_path + "'", pr_section)

    def test_push_ci_covers_paper_workflow_changes(self):
        from pathlib import Path
        workflow = Path(".github/workflows/brain_clean_v1_ci.yml").read_text(encoding="utf-8")
        push_section = workflow.split("  push:", 1)[1].split("permissions:", 1)[0]
        self.assertIn("branches: [main, brain-clean-v1]", push_section)
        self.assertIn("'.github/workflows/brain_clean_v1*.yml'", push_section)

    def test_case_study_audit_reports_are_wired_without_changing_gates(self):
        import inspect
        source = inspect.getsource(brain.main)
        self.assertIn('"NOT_REQUESTED"', source)
        self.assertIn('"REQUESTED_NO_PAIR"', source)
        self.assertIn('"ELIGIBLE_FOR_PATTERN"', source)
        self.assertIn('"REJECTED_"', source)
        self.assertIn('"case_study_audit"', source)
        self.assertIn('print("CASE_STUDY_AUDIT"', source)
        self.assertEqual(brain.MIN_LIQ, 10000.0)
        self.assertEqual(brain.MIN_VOL_1H, 5000.0)

    def test_coin_case_study_is_tracked_without_relaxing_risk_gates(self):
        coin = "GdY4Z6pYUcr3HFrABV5FEZay3J4GnjN1Uzsw6Dvxpump"
        bell = "4SiuAiB3xbE1Se9qxPfmGDZY812SxaeLRg4gwgNLpump"
        self.assertIn(coin, brain.CASE_STUDY_ADDRESSES)
        state = brain.new_state()
        requested = brain.tracking_priority(state, now=10000)
        self.assertIn(coin, requested)
        self.assertIn(bell, requested)
        self.assertLessEqual(len(requested), 8)
        self.assertEqual(brain.MIN_LIQ, 10000.0)
        self.assertEqual(brain.MIN_VOL_1H, 5000.0)
        self.assertEqual(brain.MAX_ENTRY, 10.0)

    def test_bell_case_study_uses_exact_contract(self):
        self.assertIn("4SiuAiB3xbE1Se9qxPfmGDZY812SxaeLRg4gwgNLpump",
                      brain.CASE_STUDY_ADDRESSES)

    def test_tracked_token_is_refetched_without_search(self):
        import io
        import json
        payload = [{"chainId": "solana", "pairAddress": "pool",
                    "baseToken": {"address": "mint", "symbol": "TEST"}}]
        def fresh_response(request, timeout=8):
            # Each HTTP request gets its own stream; discovery must not
            # consume the mocked response intended for the tracked pool.
            url = request.full_url
            if "/solana/mint" in url:
                return io.BytesIO(json.dumps(payload).encode())
            if "/solana/newmint" in url:
                return io.BytesIO(b"[]")
            raise AssertionError("Unexpected endpoint: " + url)

        with patch("brain_clean_v1.urllib.request.urlopen",
                   side_effect=fresh_response) as mocked:
            with patch("brain_clean_v1.discover_recent_addresses",
                       return_value=["newmint"]):
                with patch("brain_clean_v1.time.sleep"):
                    pairs = brain.fetch_pairs(queries=(), tracked_addresses=("mint",))
        self.assertEqual(len(pairs), 1)
        self.assertTrue(any("/solana/mint" in call.args[0].full_url
                            for call in mocked.call_args_list))
        self.assertTrue(any("/solana/newmint" in call.args[0].full_url
                            for call in mocked.call_args_list))

    def test_unquoted_position_does_not_disappear(self):
        state = brain.new_state()
        state["positions"]["lost:pool"] = {"key": "lost:pool", "units": 2,
                                             "entry_price": 1, "cost": 2}
        report = brain.step(state, [], 2000)
        self.assertEqual(report["counts"]["position_unpriced_hold"], 1)
        self.assertIn("lost:pool", state["positions"])

    def test_stale_quote_cannot_exit_existing_paper_position(self):
        state = brain.new_state()
        state["positions"]["mint:pool"] = {"key": "mint:pool", "units": 10,
                                           "entry_price": 1, "cost": 10}
        state["history"]["mint:pool"] = [sample(60000, 2000, price=1)]
        stale = sample(45000, 1900, price=.7)
        report = brain.step(state, [stale], 2000)
        self.assertEqual(report["counts"].get("position_stale_quote_hold"), 1)
        self.assertNotIn("paper_exit", report["counts"])
        self.assertEqual(state["cash"], 100)
        self.assertIn("mint:pool", state["positions"])
        self.assertEqual(state["closed"], [])

    def test_shadow_liquidity_audit_preserves_cash_and_marks_route_unverified(self):
        state = brain.new_state()
        key = "mint:pool"
        state["cash"] = 90.0
        state["positions"][key] = {"key": key, "symbol": "TEST", "units": 100,
            "entry_price": .1, "cost": 10.0, "entry_quote_ts": 1000,
            "entry_liquidity_usd": 15000}
        state["history"][key] = [sample(50000, 1000, key=key, price=.1)]
        low = sample(50000, 1600, key=key, price=.01)
        low["liquidity"] = 2000
        result = brain.step(state, [low], 1600)
        audit = result["shadow_exit_audit"][0]
        self.assertEqual(audit["seconds_to_first_low_liquidity"], 600)
        self.assertEqual(audit["route_status"], "UNVERIFIED")
        self.assertEqual(audit["last_liquidity_usd"], 2000)
        self.assertEqual(state["cash"], 90.0)
        self.assertIn(key, state["positions"])
        self.assertEqual(state["closed"], [])
        low2 = sample(50000, 1700, key=key, price=.009)
        low2["liquidity"] = 1500
        result2 = brain.step(state, [low2], 1700)
        self.assertEqual(result2["shadow_exit_audit"][0]["first_low_liquidity_ts"], 1600)
        self.assertEqual(result2["shadow_exit_audit"][0]["last_liquidity_usd"], 1500)

    def test_shadow_quote_missing_and_liquidity_recovery_are_not_executable(self):
        state = brain.new_state()
        key = "mint:pool"
        state["cash"] = 90.0
        state["positions"][key] = {"key": key, "symbol": "TEST", "units": 100,
            "entry_price": .1, "cost": 10.0, "entry_quote_ts": 1000}
        state["history"][key] = [sample(50000, 1000, key=key, price=.1)]
        low = sample(50000, 1600, key=key, price=.09)
        low["liquidity"] = 2000
        brain.step(state, [low], 1600)
        missing = brain.step(state, [], 1650)
        self.assertEqual(missing["shadow_exit_audit"][0]["quote_status"], "MISSING_OR_INVALID")
        self.assertEqual(missing["shadow_exit_audit"][0]["route_status"], "UNVERIFIED")
        liquid = sample(50000, 1700, key=key, price=.09)
        liquid["liquidity"] = brain.MIN_LIQ
        recovered = brain.step(state, [liquid], 1700)
        self.assertEqual(recovered["shadow_exit_audit"][0]["quote_status"], "OBSERVED_ABOVE_MIN_LIQ")
        self.assertEqual(recovered["shadow_exit_audit"][0]["route_status"], "UNVERIFIED")
        self.assertEqual(state["cash"], 90.0)
        self.assertEqual(state["closed"], [])
        self.assertIn(key, state["positions"])

    def test_shadow_identical_snapshot_is_not_proof_of_fresh_provider_data(self):
        state = brain.new_state()
        key = "mint:pool"
        state["cash"] = 90.0
        state["positions"][key] = {"key": key, "symbol": "TEST",
            "units": 100, "entry_price": .1, "cost": 10.0}
        state["history"][key] = [sample(50000, 1000, key=key, price=.1)]
        first = sample(50000, 1600, key=key, price=.09)
        first["liquidity"] = 2000
        first["volume1h"] = 0
        brain.step(state, [first], 1600)
        repeat = sample(50000, 1900, key=key, price=.09)
        repeat["liquidity"] = 2000
        repeat["volume1h"] = 0
        report = brain.step(state, [repeat], 1900)
        audit = report["shadow_exit_audit"][0]
        self.assertEqual(audit["consecutive_identical_snapshots"], 1)
        self.assertEqual(audit["snapshot_unchanged_seconds"], 300)
        self.assertFalse(audit["provider_freshness_verified"])
        self.assertEqual(report["counts"]["shadow_unchanged_snapshot_observed"], 1)
        changed = sample(50000, 2000, key=key, price=.09)
        changed["liquidity"] = 2500
        changed["volume1h"] = 0
        report = brain.step(state, [changed], 2000)
        self.assertEqual(report["shadow_exit_audit"][0]["consecutive_identical_snapshots"], 0)
        self.assertEqual(report["shadow_exit_audit"][0]["snapshot_unchanged_seconds"], 0)
        self.assertEqual(state["cash"], 90.0)
        self.assertEqual(state["closed"], [])

    def test_shadow_out_of_order_liquidity_does_not_rewrite_first_loss(self):
        state = brain.new_state()
        key = "mint:pool"
        state["cash"] = 90.0
        state["positions"][key] = {"key": key, "symbol": "TEST", "units": 100,
            "entry_price": .1, "cost": 10.0, "entry_quote_ts": 1000}
        state["history"][key] = [sample(50000, 1000, key=key, price=.1)]
        low = sample(50000, 1600, key=key, price=.09)
        low["liquidity"] = 2000
        brain.step(state, [low], 1600)
        stale = sample(50000, 1500, key=key, price=.09)
        stale["liquidity"] = 15000
        result = brain.step(state, [stale], 1700)
        self.assertEqual(result["counts"].get("shadow_stale_observation_ignored"), 1)
        self.assertEqual(result["shadow_exit_audit"][0]["last_liquidity_usd"], 2000)
        self.assertIsNone(result["shadow_exit_audit"][0]["first_liquidity_recovery_ts"])
        recovered = sample(50000, 1800, key=key, price=.09)
        recovered["liquidity"] = 15000
        result = brain.step(state, [recovered], 1800)
        self.assertEqual(result["shadow_exit_audit"][0]["first_liquidity_recovery_ts"], 1800)
        self.assertEqual(state["cash"], 90.0)
        self.assertEqual(state["closed"], [])

    def test_pillsey_illiquid_stop_does_not_invent_paper_sale(self):
        # Clean #10 recorded a stop at $2,235.84 liquidity, below MIN_LIQ.
        # Preserve the position and cash rather than crediting an unfillable sale.
        key = ("J5jxG3PFaWpj6BLEQExyC6FSqSvaTKNdQ9G3sZwBpump:"
               "13NbvbDB8ThpQdYXv7TifeU9mFKtJ2TDERpHC7m7ghzz")
        state = brain.new_state()
        state["cash"] = 90.0
        state["positions"][key] = {"key": key, "units": 212264.15094339623,
                                    "entry_price": 4.664e-05, "cost": 10.0}
        state["history"][key] = [sample(46339, 1000, key=key, price=4.664e-05)]
        illiquid = sample(2039, 1600, key=key, price=2.052e-06)
        illiquid["liquidity"] = 2235.84
        report = brain.step(state, [illiquid], 1600)
        self.assertEqual(report["counts"].get("position_low_liquidity_hold"), 1)
        self.assertNotIn("paper_exit", report["counts"])
        self.assertEqual(state["cash"], 90.0)
        self.assertIn(key, state["positions"])
        self.assertEqual(state["closed"], [])

        # A later, independently observed liquid quote can still trigger a stop.
        liquid = sample(2039, 1700, key=key, price=2.052e-06)
        liquid["liquidity"] = brain.MIN_LIQ
        report = brain.step(state, [liquid], 1700)
        self.assertEqual(report["counts"].get("paper_exit"), 1)
        self.assertNotIn(key, state["positions"])
        self.assertEqual(len(state["closed"]), 1)
        self.assertAlmostEqual(state["cash"], 90.4312103773585)

    def test_learning_summary_stop_overshoot_coverage_is_historical_safe(self):
        state = brain.new_state()
        state["closed"] = [
            {"exit_reason": "stop_15pct", "observed_move_pct": -36.72,
             "pnl_eur": -3.8, "previous_quote_price": 0.9,
             "quote_gap_seconds": 37.6, "quote_jump_pct": -33.19},
            {"exit_reason": "stop_15pct", "observed_move_pct": -25.0,
             "pnl_eur": -2.5},  # historical row; no audit metadata
            {"exit_reason": "stop_15pct", "observed_move_pct": -15.2,
             "pnl_eur": -1.6},
            {"exit_reason": "target_25pct", "observed_move_pct": 30,
             "pnl_eur": 2.7},
            {"exit_reason": "user_authorized_paper_write_off", "pnl_eur": -10},
        ]
        import copy
        before = copy.deepcopy(state)
        summary = brain.learning_summary(state)
        audit = summary["stop_overshoot_audit"]
        self.assertEqual(audit["stop_exits"], 3)
        self.assertEqual(audit["excessive_stops_below_minus_20pct"], 2)
        self.assertEqual(audit["excessive_stops_with_prior_quote_audit"], 1)
        self.assertEqual(audit["excessive_stops_missing_prior_quote_audit"], 1)
        self.assertAlmostEqual(audit["excessive_stops_realized_pnl_eur"], -6.3)
        self.assertEqual(state, before)
        self.assertFalse(summary["automatic_rule_changes"])

    def test_invalid_timestamp_never_enters_research_history(self):
        state = brain.new_state()
        for ts in (2000, 1000 - brain.MAX_AGE_SECONDS - 1):
            report = brain.step(state, [sample(60000, ts, price=0.5)], now=1000)
            self.assertEqual(report["counts"].get("research_invalid_timestamp_ignored"), 1)
            self.assertFalse(state["history"].get("mint:pool"))
        brain.step(state, [sample(60000, 1000, price=1.0)], now=1000)
        self.assertEqual(len(state["history"]["mint:pool"]), 1)
        self.assertEqual(state["history"]["mint:pool"][0]["ts"], 1000)

    def test_active_stop_rejects_future_and_aged_quotes_without_cash_mutation(self):
        state = brain.new_state()
        state["cash"] = 90.0
        state["positions"]["mint:pool"] = {
            "key": "mint:pool", "units": 10.0, "entry_price": 1.0, "cost": 10.0}
        for ts in (2000, 1000 - brain.MAX_AGE_SECONDS - 1):
            report = brain.step(state, [sample(60000, ts, price=0.5)], now=1000)
            self.assertEqual(report["counts"].get("position_invalid_timestamp_hold"), 1)
            self.assertEqual(state["cash"], 90.0)
            self.assertEqual(len(state["closed"]), 0)
        self.assertEqual(state["history"].get("mint:pool", []), [])
        report = brain.step(state, [sample(60000, 1000, price=0.65)], now=1000)
        self.assertEqual(report["counts"].get("paper_exit"), 1)
        closed = state["closed"][0]
        self.assertEqual(closed["execution_type"], "PAPER_INDICATIVE_UNVERIFIED")
        self.assertEqual(closed["route_status"], "UNVERIFIED")
        self.assertEqual(closed["stop_threshold_pct"], -15.0)
        self.assertEqual(closed["quote_age_at_poll_seconds"], 0)
        self.assertEqual(closed["exit_liquidity_usd"], 15000)

    def test_stop_audit_records_prior_quote_gap_without_changing_cash(self):
        state = brain.new_state()
        state["cash"] = 90.0
        state["positions"]["mint:pool"] = {
            "key": "mint:pool", "units": 9.9, "entry_price": 1.0, "cost": 10.0}
        state["history"]["mint:pool"] = [sample(60000, 1000, price=0.90)]
        report = brain.step(state, [sample(60000, 1040, price=0.65)], 1040)
        self.assertEqual(report["counts"].get("paper_exit"), 1)
        closed = state["closed"][0]
        self.assertEqual(closed["previous_quote_price"], 0.90)
        self.assertEqual(closed["previous_quote_ts"], 1000)
        self.assertEqual(closed["exit_quote_ts"], 1040)
        self.assertEqual(closed["quote_gap_seconds"], 40)
        self.assertEqual(closed["quote_jump_pct"], -27.78)
        self.assertEqual(closed["stop_overshoot_pct"], 20.0)
        self.assertAlmostEqual(state["cash"], 90.0 + 9.9 * 0.65 * 0.99)
        self.assertEqual(state["positions"], {})

    def test_stop_audit_without_prior_quote_does_not_invent_history(self):
        state = brain.new_state()
        state["cash"] = 90.0
        state["positions"]["mint:pool"] = {
            "key": "mint:pool", "units": 9.9, "entry_price": 1.0, "cost": 10.0}
        report = brain.step(state, [sample(60000, 1040, price=0.65)], 1040)
        self.assertEqual(report["counts"].get("paper_exit"), 1)
        closed = state["closed"][0]
        self.assertIsNone(closed["previous_quote_price"])
        self.assertIsNone(closed["quote_gap_seconds"])
        self.assertIsNone(closed["quote_jump_pct"])

    def test_low_liquidity_is_not_traded(self):
        state = brain.new_state()
        for i, cap in enumerate([60000, 42000, 45000, 50000, 56000]):
            s = sample(cap, 1000 + i * 60)
            s["liquidity"] = 100
            report = brain.step(state, [s], 1000 + i * 60)
        self.assertEqual(report["counts"]["low_liquidity"], 1)
        self.assertEqual(state["cash"], 100)

    def test_rejection_outcome_needs_future_quote(self):
        state = brain.new_state()
        first = sample(60000, 1000)
        brain.step(state, [first], 1000)
        self.assertEqual(len(state["outcomes"]), 0)
        second = sample(90000, 1899)
        brain.step(state, [second], 1899)
        self.assertEqual(len(state["outcomes"]), 0)
        third = sample(90000, 1920)
        brain.step(state, [third], 1920)
        self.assertEqual(state["outcomes"][0]["label"], "rally_25pct")
        self.assertEqual(state["outcomes"][0]["reason"], "waiting_for_4_observations")

    def test_stale_quote_cannot_label_rejection_outcome(self):
        state = brain.new_state()
        state["watchlist"]["mint:pool"] = {
            "price": 1, "ts": 1000, "reason": "waiting_for_4_observations"}
        state["history"]["mint:pool"] = [sample(60000, 2000, price=1)]
        report = brain.step(state, [sample(90000, 1900, price=1.5)], 2000)
        self.assertEqual(state["outcomes"], [])
        self.assertIn("mint:pool", state["watchlist"])
        self.assertNotIn("outcome_rally_25pct", report["counts"])

    def test_shallow_dip_cannot_hide_later_collapse(self):
        series = [sample(c, 1000 + i * 30) for i, c in
                  enumerate([60000, 42000, 10000, 45000, 50000])]
        self.assertFalse(brain.staircase(series)[0])

    def test_pillsey_new_peak_collapse_cannot_reuse_older_staircase(self):
        # Exact Solana mint/pool observed in Clean V1 schedule run 41137991511.
        # The old 27% dip was followed by a higher peak and a 61% collapse.
        mint = "J5jxG3PFaWpj6BLEQExyC6FSqSvaTKNdQ9G3sZwBpump"
        pool = "13NbvbDB8ThpQdYXv7TifeU9mFKtJ2TDERpHC7m7ghzz"
        observed = [
            (0, 56425, 0.00005679),
            (36, 41071, 0.00004134),
            (72, 60555, 0.00006095),
            (108, 76991, 0.00007749),
            (144, 114196, 0.00011490),
            (305, 44804, 0.00004509),
            (341, 46339, 0.00004664),
        ]
        series = [sample(cap, 1000 + offset, key=mint + ":" + pool, price=price)
                  for offset, cap, price in observed]
        for observation in series:
            observation["address"] = mint
            observation["pool"] = pool
            observation["symbol"] = "PILLSEY"
        self.assertEqual(brain.staircase(series), (False, "no_qualified_staircase"))
        state = brain.new_state()
        state["history"][series[0]["key"]] = series[:-1]
        report = brain.step(state, [series[-1]], series[-1]["ts"])
        self.assertNotIn("paper_entry", report["counts"])
        self.assertEqual(state["cash"], 100.0)
        self.assertEqual(state["positions"], {})

    def test_cap_recovery_without_price_pattern_is_rejected(self):
        series = [sample(c, 1000 + i * 30, price=p) for i, (c, p) in
                  enumerate(zip([60000, 42000, 45000, 50000], [1, .2, .3, .4]))]
        self.assertFalse(brain.staircase(series)[0])

    def test_mixed_pools_and_close_timestamps_are_rejected(self):
        series = [sample(c, 1000 + i * 30) for i, c in
                  enumerate([60000, 42000, 45000, 50000])]
        series[0]["key"] = "other:pool"
        self.assertFalse(brain.staircase(series)[0])
        series[0]["key"] = "mint:pool"
        series[-1]["ts"] = series[-2]["ts"] + 10
        self.assertFalse(brain.staircase(series)[0])

    def test_unadmitted_quote_cannot_reuse_previous_signal(self):
        state = brain.new_state()
        state["history"]["mint:pool"] = [sample(c, 1000 + i * 30)
            for i, c in enumerate([60000, 42000, 45000, 50000])]
        report = brain.step(state, [sample(51000, 1100)], 1100)
        self.assertEqual(report["counts"].get("non_independent_observation"), 1)
        self.assertEqual(state["positions"], {})

    def test_stale_or_unliquid_quote_cannot_value_paper_equity(self):
        import tempfile
        import os
        import json
        state = brain.new_state()
        state["cash"] = 90
        state["positions"]["mint:pool"] = {"key": "mint:pool", "units": 10,
                                            "entry_price": 1, "cost": 10}
        state["history"]["mint:pool"] = [sample(60000, 2000, price=1)]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(brain, "STATE_FILE", os.path.join(tmp, "state.json")), \
                 patch.object(brain, "REPORT_FILE", os.path.join(tmp, "report.json")), \
                 patch.object(brain, "POLL_CYCLES", 1), \
                 patch.object(brain, "fetch_pairs", return_value=[]), \
                 patch.object(brain, "load_state", return_value=state):
                brain.main()
            with open(os.path.join(tmp, "report.json")) as f:
                report = json.load(f)
        self.assertIsNone(report["equity_eur"])

    def test_missing_restored_ledger_fails_closed_on_repeat_paper_run(self):
        import os
        import tempfile
        env = {"GITHUB_ACTIONS": "true",
               "GITHUB_WORKFLOW": "Brain Clean V1 - isolated PAPER launch",
               "GITHUB_RUN_NUMBER": "2", "GITHUB_RUN_ATTEMPT": "1"}
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "missing-state.json")
            with patch.dict(os.environ, env):
                with self.assertRaisesRegex(RuntimeError, "refusing ledger reset"):
                    brain.load_state(missing)
                with patch.dict(os.environ, {"GITHUB_RUN_NUMBER": "1",
                                             "GITHUB_RUN_ATTEMPT": "2"}):
                    with self.assertRaisesRegex(RuntimeError, "refusing ledger reset"):
                        brain.load_state(missing)
                with patch.dict(os.environ, {"GITHUB_RUN_NUMBER": "1",
                                             "GITHUB_RUN_ATTEMPT": "1"}):
                    self.assertEqual(brain.load_state(missing)["cash"], 100)

    def test_one_token_cannot_be_traded_twice_via_different_pools(self):
        for previously_closed in (False, True):
            with self.subTest(previously_closed=previously_closed):
                state = brain.new_state()
                prior = {"key": "mint:pool1", "units": 10,
                         "entry_price": 1, "cost": 10}
                if previously_closed:
                    state["closed"].append(prior)
                else:
                    state["positions"]["mint:pool1"] = prior
                    state["cash"] = 90
                for i, cap in enumerate([60000, 42000, 45000, 50000]):
                    now = 1000 + i * 60
                    report = brain.step(state, [
                        sample(cap, now, key="mint:pool2")], now)
                expected = ("already_traded_token" if previously_closed
                            else "already_open_token_other_pool")
                self.assertEqual(report["counts"].get(expected), 1)
                self.assertNotIn("paper_entry", report["counts"])
                self.assertNotIn("mint:pool2", state["positions"])
                self.assertEqual(state["cash"], 100 if previously_closed else 90)

    def test_no_legacy_portfolio_import(self):
        import tempfile
        import json
        import os
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w") as f:
                json.dump({"version": 10, "cash": 500}, f)
            with self.assertRaises(ValueError):
                brain.load_state(path)


class AuthorizedWriteOffTests(unittest.TestCase):
    def test_exact_holdings_closed_without_crediting_cash_and_only_once(self):
        state = brain.new_state()
        state["cash"] = 64.0955
        for key in brain.USER_PAPER_WRITE_OFFS:
            state["positions"][key] = {"key": key, "symbol": "TEST", "cost": 10, "units": 5}
            state["history"][key] = [{"price": .001, "liquidity": 2000, "ts": 100}]
        other = {"key": "other:pool", "symbol": "RAM", "cost": 10}
        state["positions"]["other:pool"] = other.copy()
        brain.apply_user_paper_write_offs(state)
        brain.apply_user_paper_write_offs(state)
        self.assertEqual(state["cash"], 64.0955)
        self.assertEqual(state["positions"], {"other:pool": other})
        self.assertEqual(len(state["closed"]), 2)
        self.assertEqual(sum(x["pnl_eur"] for x in state["closed"]), -20)
        for row in state["closed"]:
            self.assertIsNone(row["exit_price"])
            self.assertFalse(row["execution_verified"])
            self.assertEqual(row["last_observed_liquidity"], 2000)
        self.assertEqual(len(state["history"]), 2)

    def test_write_off_survives_reload_and_does_not_touch_other_closed_records(self):
        import tempfile, os
        state = brain.new_state()
        key = brain.USER_PAPER_WRITE_OFFS[0]
        state["positions"][key] = {"key": key, "cost": 10}
        state["closed"] = [{"key": "prior:pool", "pnl_eur": 2}]
        brain.apply_user_paper_write_offs(state)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            brain.save_json(path, state)
            restored = brain.load_state(path)
            brain.apply_user_paper_write_offs(restored)
        self.assertEqual(restored, state)
        self.assertEqual(restored["closed"][0], {"key": "prior:pool", "pnl_eur": 2})



class StopExitAuditRegressionTests(unittest.TestCase):
    def test_stop_evidence_coverage_rejects_nonfinite_values(self):
        valid = {"exit_reason": "stop_15pct", "quote_gap_seconds": 60,
                 "quote_jump_pct": -20, "exit_liquidity_usd": 15000,
                 "quote_age_at_poll_seconds": 0, "route_status": "UNVERIFIED"}
        self.assertTrue(brain.complete_stop_evidence(valid))
        for field, value in (("exit_liquidity_usd", float("nan")),
                             ("quote_age_at_poll_seconds", float("inf")),
                             ("exit_liquidity_usd", -1),
                             ("quote_age_at_poll_seconds", True),
                             ("route_status", "")):
            bad = dict(valid)
            bad[field] = value
            self.assertFalse(brain.complete_stop_evidence(bad), field)
        state = brain.new_state()
        state["closed"] = [valid, {**valid, "exit_liquidity_usd": float("nan")}]
        audit = brain.learning_summary(state)["stop_overshoot_audit"]
        self.assertEqual(audit["complete_stop_evidence"], 1)
        self.assertEqual(audit["stop_evidence_coverage_pct"], 50.0)

    def test_stop_diagnosis_separates_evidence_from_unknowns(self):
        observed = {"exit_reason": "stop_15pct", "quote_gap_seconds": 120,
                    "quote_jump_pct": -25, "exit_liquidity_usd": 2000,
                    "quote_age_at_poll_seconds": 10, "execution_verified": False}
        flags = brain.stop_loss_diagnosis(observed)
        self.assertIn("QUOTE_INTERVAL_OVER_60S", flags)
        self.assertIn("OBSERVED_PRICE_GAP_15PCT", flags)
        self.assertIn("BELOW_MIN_LIQUIDITY", flags)
        self.assertIn("EXECUTION_UNVERIFIED", flags)
        self.assertNotIn("STALE_EXIT_QUOTE", flags)
        unknown = brain.stop_loss_diagnosis({"exit_reason": "stop_15pct"})
        self.assertIn("QUOTE_INTERVAL_UNKNOWN", unknown)
        self.assertIn("PRICE_GAP_UNKNOWN", unknown)
        self.assertIsNone(brain.stop_loss_diagnosis({"exit_reason": "target_25pct"}))
        state = brain.new_state()
        state["closed"] = [observed]
        counts = brain.learning_summary(state)["stop_overshoot_audit"]["stop_diagnostic_counts"]
        self.assertEqual(counts["OBSERVED_PRICE_GAP_15PCT"], 1)

    def test_quote_gap_median_even_odd_and_corrupt_legacy(self):
        self.assertIsNone(brain.median_quote_gap([]))
        self.assertEqual(brain.median_quote_gap([
            {"quote_gap_seconds": 20}, {"quote_gap_seconds": 100}]), 60)
        self.assertEqual(brain.median_quote_gap([
            {"quote_gap_seconds": 20}, {"quote_gap_seconds": 60},
            {"quote_gap_seconds": 100}]), 60)
        self.assertEqual(brain.median_quote_gap([
            {"quote_gap_seconds": -10}, {"quote_gap_seconds": float("nan")},
            {"quote_gap_seconds": None}, {"quote_gap_seconds": True},
            {"quote_gap_seconds": 30}, {"quote_gap_seconds": 90}]), 60)


    def test_stop_exit_is_explicitly_unverified_and_overshoot_measured(self):
        state = brain.new_state()
        state["cash"] = 90.0
        state["positions"]["mint:pool"] = {
            "key": "mint:pool", "symbol": "TEST", "units": 10.0,
            "entry_price": 1.0, "cost": 10.0,
        }
        state["history"]["mint:pool"] = [sample(100000, 1000, price=1.0)]
        report = brain.step(state, [sample(70000, 1060, price=.7)], 1060)
        self.assertEqual(report["counts"].get("paper_exit"), 1)
        row = state["closed"][-1]
        self.assertEqual(row["exit_reason"], "stop_15pct")
        self.assertAlmostEqual(row["stop_overshoot_pct"], 15.0)
        self.assertTrue(row["stop_breached"])
        self.assertTrue(row["stop_overshoot_alert"])
        self.assertEqual(row["stop_overshoot_severity"], "HIGH")
        self.assertEqual(row["route_status"], "UNVERIFIED")
        self.assertIsNone(row["realizable_proceeds_eur"])
        audit = brain.learning_summary(state)["stop_overshoot_audit"]
        self.assertEqual(audit["classified_high"], 1)
        self.assertEqual(audit["classified_severe"], 0)
        self.assertEqual(audit["classification_missing_legacy"], 0)
        self.assertEqual(audit["unverified_stop_exits"], 1)
        self.assertEqual(audit["median_quote_gap_seconds"], 60)
        self.assertEqual(audit["complete_stop_evidence"], 1)
        self.assertEqual(audit["stop_evidence_coverage_pct"], 100.0)
        state["closed"].append({"exit_reason": "stop_15pct", "observed_move_pct": -29})
        legacy = brain.learning_summary(state)["stop_overshoot_audit"]
        self.assertEqual(legacy["complete_stop_evidence"], 1)
        self.assertEqual(legacy["stop_evidence_coverage_pct"], 50.0)
        self.assertEqual(row["quote_gap_seconds"], 60)
        self.assertEqual(row["route_status"], "UNVERIFIED")
        self.assertEqual(row["execution_type"], "PAPER_INDICATIVE_UNVERIFIED")
        self.assertFalse(row["execution_verified"])
        self.assertIsNone(row["realizable_proceeds_eur"])
        self.assertEqual(row["exit_liquidity_usd"], 15000)
        self.assertAlmostEqual(state["cash"], 96.93)
        self.assertEqual(state["positions"], {})
        self.assertIsNone(brain.learning_summary(state)["stop_overshoot_audit"]["verified_stop_fills"])

if __name__ == "__main__":
    unittest.main()

