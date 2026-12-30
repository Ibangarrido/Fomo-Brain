"""Read-only stop shadow and replay of PAPER2 #422. No orders, ledger or fills.

A stop request latches on an identified fresh indicative observation even if
liquidity is inadequate; only executable quote evidence could diagnose a
realizable estimate, and a quote is not execution. Historical prices are not
quotes of exact size and never produce estimated execution or savings.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import zipfile

FIXTURE_SHA256 = "09cb5b5fbef01000bd101a7a0899ceb1cb912c2589634ffe1b3d0106084102f2"
STATE = "brain_clean_v1_paper2_state.json"
REPORT = "brain_clean_v1_paper2_report.json"
EXPECTED_RUN = "51993742129"
EXPECTED_CLOSED = 105
STOP_BPS = 1500
MAX_AGE = 120
MIN_LIQUIDITY_USD = 10000  # diagnostic label for archived PAPER2 gate, not a new order gate

def number(x):
    return type(x) in (float, int) and math.isfinite(x)

class StopShadow:
    def __init__(self, identity, entry_price):
        if not isinstance(identity, str) or not identity or not number(entry_price) or entry_price <= 0:
            raise ValueError("invalid position")
        self.identity = identity
        self.entry_price = entry_price
        self.pending = False
        self.first_stop_ts = None
        self.previous_ts = None
        self.censored = []

    def observe(self, identity, price, ts, now, liquidity=None):
        fresh = (identity == self.identity and number(ts) and number(now)
                 and 0 <= now-ts <= MAX_AGE
                 and (self.previous_ts is None or ts > self.previous_ts)
                 and number(price) and price > 0)
        if fresh:
            if self.previous_ts is not None and ts-self.previous_ts > MAX_AGE:
                self.censored.append([self.previous_ts, ts])
            self.previous_ts = ts
            if price * 10000 <= self.entry_price * (10000-STOP_BPS):
                self.pending = True
                if self.first_stop_ts is None:
                    self.first_stop_ts = ts
        return dict(stop_state="STOP_INDICATIVE_PENDING" if self.pending else
                    "NO_STOP_OBSERVED" if fresh else "UNKNOWN",
                    observation_valid=fresh, first_stop_ts=self.first_stop_ts,
                    low_liquidity=(liquidity < MIN_LIQUIDITY_USD if number(liquidity) else None),
                    execution_verified=False, realized_raw=None, entry_authorized=False)

def replay_row(row, history):
    key = row["key"]
    entry, exit_ = row["entry_quote_ts"], row["exit_quote_ts"]
    points = {}
    conflicting = set()
    def add(ts, price, liquidity, source):
        if not (number(ts) and entry <= ts <= exit_ and number(price) and price > 0):
            return
        if ts in points:
            old=points[ts]
            if old[0] != price or (old[1] is not None and liquidity is not None and old[1] != liquidity):
                conflicting.add(ts)
                return
            if liquidity is None:
                return
        points[ts]=(price, liquidity if number(liquidity) else None, source)
    add(entry, row["entry_price"], row["entry_liquidity_usd"], "closed.entry")
    for p in history:
        if p.get("key") == key:
            add(p.get("ts"), p.get("price"), p.get("liquidity"), "retained_history")
    add(row["previous_quote_ts"], row["previous_quote_price"], None, "closed.previous")
    add(exit_, row["exit_price"], row["exit_liquidity_usd"], "closed.exit")
    monitor=StopShadow(key,row["entry_price"])
    for ts, (price, liquidity, _) in sorted(points.items()):
        if ts not in conflicting:
            monitor.observe(key,price,ts,ts,liquidity)
    audit=row.get("shadow_exit_audit") or {}
    lo=audit.get("first_low_liquidity_ts")
    hi=audit.get("first_liquidity_recovery_ts")
    low=audit.get("first_low_liquidity_usd")
    prev_breached=(row["previous_quote_price"]*10000<=row["entry_price"]*(10000-STOP_BPS))
    below_gate_interval=(all(number(x) for x in (lo,hi,low)) and entry<=lo<hi<=exit_
                         and low<MIN_LIQUIDITY_USD)
    if row["symbol"]=="BRO" and below_gate_interval and lo<=row["previous_quote_ts"]<hi and prev_breached:
        case="liquidity_retention_consistent"
    elif row["symbol"]=="XEXE" and row["quote_gap_seconds"]>MAX_AGE and row["stop_breached"]:
        case="blindness_gap"
    elif row["symbol"]=="BITCOINU" and 0<row["quote_gap_seconds"]<=MAX_AGE and row["stop_breached"] and not prev_breached:
        case="sampled_jump"
    elif row["symbol"]=="ATTENTION" and row["exit_reason"]=="target_25pct" and monitor.censored:
        case="blind_luck_censored"
    else:
        case="unknown"
    return dict(symbol=row["symbol"],key=key,exit_reason=row["exit_reason"],
                case=case, observations_retained=len(points)-len(conflicting),
                conflicting_timestamps=sorted(conflicting), observed_intervals_over_120s=monitor.censored,
                max_observed_interval_s=max((b-a for a,b in monitor.censored),default=None),
                historical_gap_before_exit_s=row["quote_gap_seconds"],
                historical_jump_pct=row["quote_jump_pct"], historical_move_pct=row["observed_move_pct"],
                historical_indicative_pnl_eur=row["pnl_eur"],
                historical_stop_overshoot_pct=row["stop_overshoot_pct"],
                historical_stop_overshoot_alert=row["stop_overshoot_alert"],
                historical_first_low_liquidity_ts=lo,historical_low_liquidity_usd=low,
                historical_liquidity_recovery_ts=hi,
                previous_price_stop_breached=prev_breached,
                shadow_first_observed_stop_ts=monitor.first_stop_ts,
                stop_request_latched=monitor.pending,
                execution_verified=False, realizable_proceeds_eur=None, hypothetical_savings_eur=None)

def replay_archive(source):
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    if digest!=FIXTURE_SHA256:
        raise ValueError("PAPER2 #422 exact ZIP SHA-256 mismatch")
    with zipfile.ZipFile(source) as z:
        state=json.loads(z.read(STATE))
        report=json.loads(z.read(REPORT))
    if report["run"]["id"]!=EXPECTED_RUN or len(state["closed"])!=EXPECTED_CLOSED:
        raise ValueError("unexpected historical run or closed count")
    rows=[replay_row(row,state["history"].get(row["key"],[])) for row in state["closed"]]
    return dict(archive_sha256=digest,run_id=EXPECTED_RUN,closed_count=len(rows),
                exit_reason_counts=dict(Counter(r["exit_reason"] for r in rows)),
                case_counts=dict(Counter(r["case"] for r in rows)),
                verified_historical_fills=sum(r["execution_verified"] is True for r in state["closed"]),
                verified_replay_fills=0,
                historical_indicative_pnl_eur=sum(r["historical_indicative_pnl_eur"] for r in rows),
                historical_stops_with_overshoot_alert=sum(r["historical_stop_overshoot_alert"] is True for r in rows),
                censored_or_sparse_observed_intervals_rows=sum(bool(r["observed_intervals_over_120s"]) for r in rows),
                stop_requests_latched=sum(r["stop_request_latched"] for r in rows),
                entries_authorized=False, funds_eur=0, rows=rows,
                limitation="Partial retained historical marks only. An interval is not proof of no data outside this ZIP; no exact-size executable quotes, no fills or counterfactual P&L. Causal interpretations for named cases limited to explicit evidence; all others UNKNOWN.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    result=replay_archive(args.archive)
    with args.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k!="rows"},indent=2))

if __name__=="__main__":
    main()
