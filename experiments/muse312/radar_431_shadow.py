"""Read-only PAPER2 #312 shadow. Never call step(), main(), or a trading API.

Freeze the source watch population at the audited snapshot time to validate
rotation, independently of live wall time. Report live pair age separately.
Market responses are indicative, not executable routes/fills.
"""
import argparse
import collections
import hashlib
import json
import math
import os
import re
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import radar_431_engine as brain
from audit import classify_exits, coverage, valid_positive

SOURCE_RUN = "50588329795"
SOURCE_SHA256 = "4d95e8deddfffc7ba726bdfca43d70d02a1fe0483fdbe6516ae0ec3b51f6338e"
STATE_NAME = "brain_clean_v1_paper2_state.json"
REPORT_NAME = "brain_clean_v1_paper2_report.json"
CURSORS = ("watch_cursor", "isolated_cursor")
MUTABLE = {*CURSORS, "tracking_coverage"}
POLLS = 7
POLL_INTERVAL = 30
MAX_POLL_SECONDS = 45
BRANCH = "experimental/muse-312-validation"
GROUPS = {"active": "selected_active_contracts", "radar": "selected_watch_contracts",
          "isolated": "selected_isolated_contracts", "signals": "selected_signal_contracts",
          "cases": "selected_case_study_contracts"}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def protected_digest(state):
    return digest({k: v for k, v in state.items() if k not in MUTABLE})


def source(path):
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("Source archive SHA-256 mismatch")
    with zipfile.ZipFile(path) as z:
        state = json.loads(z.read(STATE_NAME))
        report = json.loads(z.read(REPORT_NAME))
    if (str(state["last_run"]["id"]) != SOURCE_RUN
            or state["portfolio_id"] != "clean-v1-paper-2"):
        raise ValueError("Wrong baseline portfolio/run")
    reference = datetime.fromisoformat(report["at"]).timestamp()
    contributions = 100 + sum(x["amount_eur"] for x in state["virtual_capital_contributions"].values())
    realized = math.fsum(x["pnl_eur"] for x in state["closed"])
    isolated_cost = math.fsum(x["cost"] for x in state["isolated_positions"].values())
    active_cost = math.fsum(x["cost"] for x in state["positions"].values())
    baseline = dict(source_run=SOURCE_RUN, source_sha256=SOURCE_SHA256,
                    reference_ts=reference, protected_sha256=protected_digest(state),
                    contributions_eur=contributions, cash_eur=state["cash"],
                    realized_eur=realized, closed=len(state["closed"]),
                    active=len(state["positions"]), isolated=len(state["isolated_positions"]),
                    isolated_cost_eur=isolated_cost, active_cost_eur=active_cost)
    if (contributions != 300 or round(state["cash"], 2) != 126.01
            or round(realized, 2) != 6.01 or baseline["closed"] != 70
            or baseline["active"] != 0 or baseline["isolated"] != 18
            or abs(contributions + realized - isolated_cost - active_cost - state["cash"]) > 1e-6):
        raise ValueError("Baseline reconciliation failed")
    return state, baseline


def eligible(state, reference):
    active = {k.split(":", 1)[0] for k in state["positions"]}
    isolated = {k.split(":", 1)[0] for k in state["isolated_positions"]} - active
    radar = {k.split(":", 1)[0] for k, w in state["watchlist"].items()
             if 0 <= reference - w["ts"] <= 86400 and not w.get("anomaly_seen")} - active - isolated
    return {"radar": sorted(radar), "isolated": sorted(isolated), "active": sorted(active)}


def targets(state, group, address, reference):
    if group == "radar":
        mapping = {k: v for k, v in state["watchlist"].items()
                   if 0 <= reference - v["ts"] <= 86400 and not v.get("anomaly_seen")}
    elif group == "active":
        mapping = state["positions"]
    elif group == "isolated":
        mapping = state["isolated_positions"]
    else:
        return []
    rows = []
    for key, value in mapping.items():
        if key.split(":", 1)[0] != address:
            continue
        hist = state["history"].get(key, [])
        last = hist[-1] if hist else {}
        age = last.get("age_seconds")
        age_at_baseline = age + reference - last["ts"] if isinstance(age, (int, float)) and "ts" in last else None
        rows.append({"pair": key.split(":", 1)[1], "snapshot_reason": value.get("reason"),
                     "snapshot_age_seconds": age_at_baseline})
    return rows


def quote(address, timeout):
    if not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
        raise ValueError("Invalid Solana mint")
    url = "https://api.dexscreener.com/token-pairs/v1/solana/" + address
    request = urllib.request.Request(url, headers={"User-Agent": "BrainPAPERShadow/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    if not isinstance(payload, list):
        raise ValueError("Expected list of pairs")
    return payload


def observe_address(state, group, address, reference, deadline, fetch=quote):
    expected = targets(state, group, address, reference)
    row = {"group": group, "address": address, "expected_pools": expected, "attempted": False,
           "error": None, "pairs": [], "received": False, "exact_pools_received": []}
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            row["error"] = "poll_budget_exhausted"
            return row
        row["attempted"] = True
        payload = fetch(address, min(8, remaining))
        received_at = time.time()
        for pair in payload:
            if (not isinstance(pair, dict) or pair.get("chainId") != "solana"
                    or (pair.get("baseToken") or {}).get("address") != address
                    or not pair.get("pairAddress")):
                continue
            s = brain.sample(pair, received_at)
            valid = valid_positive(pair.get("priceUsd"))
            row["pairs"].append({"pair": s["pool"], "price_usd": s["price"], "liquidity_usd": s["liquidity"],
                                 "market_cap": s["cap"] if valid_positive(pair.get("marketCap") or pair.get("fdv")) else None, "volume_1h": s["volume1h"],
                                 "pair_created_at_ms": pair.get("pairCreatedAt"),
                                 "age_seconds": ((received_at - float(pair["pairCreatedAt"])/1000) if valid_positive(pair.get("pairCreatedAt")) and float(pair["pairCreatedAt"])/1000 <= received_at else None), "quote_received": valid,
                                 "current_gate": brain.gate(s), "observed_at": received_at})
        target_pools = {x["pair"] for x in expected}
        row["exact_pools_received"] = sorted({p["pair"] for p in row["pairs"] if p["quote_received"] and p["pair"] in target_pools})
        row["received"] = bool(row["exact_pools_received"]) if expected else any(p["quote_received"] for p in row["pairs"])
        row["retrieved_at"] = received_at
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        row["error"] = type(exc).__name__ + ": " + str(exc)[:180]
    return row


def poll(state, baseline, population, sequence, fetch=quote, pause=time.sleep):
    start = time.time()
    deadline = time.monotonic() + MAX_POLL_SECONDS
    before = {k: state.get(k, 0) for k in CURSORS}
    requested = brain.tracking_priority(state, now=baseline["reference_ts"])
    cov = state["tracking_coverage"]
    groups = {g: list(cov[k]) for g, k in GROUPS.items()}
    active_n = len(population["active"])
    isolated_n = min(1, len(population["isolated"]), 8 - min(active_n, 8))
    radar_n = min(len(population["radar"]), 8 - min(active_n, 8) - isolated_n)
    selected = [a for g in GROUPS for a in groups[g]]
    allocation_ok = (len(requested) <= 8 and len(set(requested)) == len(requested)
                     and set(requested) == set(selected) and len(selected) == len(requested)
                     and set(groups["active"]) == set(population["active"])
                     and len(groups["radar"]) == radar_n and len(groups["isolated"]) == isolated_n)
    cursor_ok = True
    for group, cursor in (("radar", "watch_cursor"), ("isolated", "isolated_cursor")):
        pop = population[group]
        idx = before[cursor] % len(pop) if pop else 0
        count = len(groups[group])
        expect = (pop[idx:] + pop[:idx])[:count]
        cursor_ok &= groups[group] == expect and state[cursor] == ((idx + count) % len(pop) if pop else 0)
    if protected_digest(state) != baseline["protected_sha256"]:
        raise RuntimeError("Protected state changed")
    owners = {a: g for g, addrs in groups.items() for a in addrs}
    observations = []
    for address in requested:
        observations.append(observe_address(state, owners[address], address, baseline["reference_ts"], deadline, fetch))
        pause(0.35)
    if protected_digest(state) != baseline["protected_sha256"]:
        raise RuntimeError("Protected state changed after observations")
    counts = {}
    for group in GROUPS:
        rows = [r for r in observations if r["group"] == group]
        counts[group] = {"selected": len(rows), "attempted": sum(r["attempted"] for r in rows),
                         "received": sum(r["received"] for r in rows),
                         "missing": sum(not r["received"] for r in rows)}
    return {"number": sequence, "started_at": start, "ended_at": time.time(),
            "run_id": os.environ.get("GITHUB_RUN_ID", "offline"),
            "head_sha": os.environ.get("GITHUB_SHA", "offline"),
            "allocation": cov["allocation"], "groups": groups, "cursors_before": before,
            "cursors_after": {k: state[k] for k in CURSORS}, "allocation_ok": allocation_ok,
            "cursor_ok": bool(cursor_ok), "counts": counts, "observations": observations}


def summarize(polls, population):
    radar_rows = [r for p in polls for r in p["observations"] if r["group"] == "radar"]
    snapshot_reasons = collections.Counter(x["snapshot_reason"] for r in radar_rows for x in r["expected_pools"])
    # Match exact watch pools; a new different pool is not an exact watch quote.
    exact_pairs = [pair for r in radar_rows for pair in r["pairs"] if pair["pair"] in r["exact_pools_received"]]
    live_gate_reasons = collections.Counter(p["current_gate"] or "gate_passed" for p in exact_pairs)
    ages = [p["age_seconds"] for p in exact_pairs if p["age_seconds"] is not None and p["age_seconds"] >= 0]
    totals = {g: {k: sum(p["counts"][g][k] for p in polls) for k in ("selected", "attempted", "received", "missing")} for g in GROUPS}
    radar_good_polls = sum(p["counts"]["radar"]["received"] > 0 for p in polls)
    unique_runs = sorted({p["run_id"] for p in polls})
    gaps = [max(0, b["started_at"] - a["ended_at"]) for a, b in zip(polls, polls[1:])]
    criteria = {"minimum_20_polls_three_runs": len(polls) >= 20 and len(unique_runs) >= 3,
                "every_allocation_correct_no_active_omitted": bool(polls) and all(p["allocation_ok"] for p in polls),
                "all_cursors_respect_rotation": bool(polls) and all(p["cursor_ok"] for p in polls),
                "radar_received_in_majority_of_polls": 2 * radar_good_polls > len(polls),
                "all_selected_addresses_attempted": all(t["selected"] == t["attempted"] for t in totals.values()),
                "protected_baseline_intact": True,
                "ages_and_reasons_logged": all("age_seconds" in pair and "market_cap" in pair for pair in exact_pairs)}
    return {"polls": len(polls), "distinct_run_ids": unique_runs,
            "radar_polls_with_exact_quote": radar_good_polls, "totals": totals,
            "radar_unique_requested": len({r["address"] for r in radar_rows}), "radar_population": len(population["radar"]),
            "isolated_unique_requested": len({a for p in polls for a in p["groups"]["isolated"]}),
            "isolated_population": len(population["isolated"]),
            "snapshot_watch_reason_counts_per_selected_pool": dict(snapshot_reasons),
            "live_gate_reason_counts_per_exact_positive_quote": dict(live_gate_reasons),
            "quoted_pool_age_counts": {"0_to_3min": sum(a <= 180 for a in ages),
                                        "3_to_5min": sum(180 < a <= 300 for a in ages),
                                        "5min_to_6hours": sum(300 < a <= 21600 for a in ages),
                                        "over_6hours": sum(a > 21600 for a in ages),
                                        "unknown": len(exact_pairs) - len(ages)},
            "maximum_gap_seconds": max(gaps, default=0), "gap_seconds": gaps,
            "criteria": criteria, "passes": all(criteria.values()),
            "scope": "Frozen #312 watchlist rotation only; no new-pair discovery or execution proof."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--stage", required=True, type=int, choices=(1, 2, 3))
    parser.add_argument("--previous")
    parser.add_argument("--previous-sha")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if os.environ.get("GITHUB_REF_NAME") != BRANCH or os.environ.get("GITHUB_EVENT_NAME") != "push":
        raise RuntimeError("Run only in dedicated experimental push workflow")
    state, baseline = source(args.source)
    population = eligible(state, baseline["reference_ts"])
    if len(population["radar"]) != 70 or len(population["isolated"]) != 18:
        raise RuntimeError("Frozen population does not match audited #312")
    polls = []
    if args.stage > 1:
        previous = json.loads(Path(args.previous).read_text())
        if (previous["stage"] != args.stage - 1 or not previous["stage_complete"]
                or previous["head_sha"] != args.previous_sha
                or previous["baseline"] != baseline or previous["population"] != population
                or len(previous["polls"]) != POLLS * (args.stage - 1)
                or str(os.environ["GITHUB_RUN_ID"]) in {p["run_id"] for p in previous["polls"]}):
            raise RuntimeError("Predecessor provenance/count mismatch")
        polls = previous["polls"]
        for cursor in CURSORS:
            state[cursor] = polls[-1]["cursors_after"][cursor]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    for i in range(POLLS):
        p = poll(state, baseline, population, len(polls) + 1)
        polls.append(p)
        report = {"mode": "PAPER ONLY - read-only shadow", "stage": args.stage,
                  "stage_complete": i + 1 == POLLS, "head_sha": os.environ["GITHUB_SHA"],
                  "run_id": os.environ["GITHUB_RUN_ID"], "baseline": baseline, "population": population,
                  "polls": polls, "summary": summarize(polls, population),
                  "exit_classification": classify_exits(state), "temporal_coverage": coverage(polls)}
        out.write_text(json.dumps(report, indent=2, allow_nan=False))
        print("SHADOW_POLL", p["number"], json.dumps(p["counts"]), flush=True)
        if i < POLLS - 1:
            time.sleep(max(0, POLL_INTERVAL - (time.time() - p["started_at"])))
    if protected_digest(state) != baseline["protected_sha256"]:
        raise RuntimeError("Ledger digest changed")
    print("SHADOW_RESULT", json.dumps(report["summary"]), flush=True)
    # A bad measurement must still be preserved and subsequently audited.
    # Final outcome is based on the frozen criteria, not workflow green alone.
    if args.stage == 3 and not report["summary"]["passes"]:
        raise RuntimeError("Final shadow criteria failed; audit uploaded independently")


if __name__ == "__main__":
    main()

