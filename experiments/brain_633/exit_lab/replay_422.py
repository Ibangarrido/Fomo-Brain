"""Read-only, hash-pinned replay of the exact 105 closures; emits new report files."""
import argparse, csv, hashlib, json, zipfile
from collections import Counter
from pathlib import Path
from exit_guard import evaluate_entry_evidence, evaluate_exit, STOP_PCT, EXCESS_PCT, MAX_AGE

EXPECTED_SHA256 = "09cb5b5fbef01000bd101a7a0899ceb1cb912c2589634ffe1b3d0106084102f2"
EXPECTED_BYTES = 313915
STATE = "brain_clean_v1_paper2_state.json"
REPORT = "brain_clean_v1_paper2_report.json"

def pct(mark, entry):
    try:
        return (mark/entry - 1)*100 if entry>0 and mark is not None else None
    except (TypeError,ValueError,ZeroDivisionError):
        return None

def classify(c):
    stop = str(c.get("exit_reason","")).startswith("stop_")
    gap = c.get("quote_gap_seconds")
    move = c.get("observed_move_pct")
    prev = pct(c.get("previous_quote_price"),c.get("entry_price"))
    a = c.get("shadow_exit_audit") or {}
    if not stop:
        return "blind_luck_censored" if c.get("symbol")=="ATTENTION" else "target_no_protection_claim"
    if prev is not None and prev <= STOP_PCT and a.get("first_low_liquidity_ts") is not None and a.get("first_liquidity_recovery_ts") is not None:
        return "liquidity_retention"
    if gap is not None and gap > MAX_AGE:
        return "monitoring_blindness"
    if gap is not None and 0 <= gap <= MAX_AGE and prev is not None and prev > STOP_PCT and move is not None and move <= STOP_PCT:
        return "poll_jump"
    return "uncertain_stop"

def replay(path):
    raw=Path(path).read_bytes()
    h=hashlib.sha256(raw).hexdigest()
    if len(raw)!=EXPECTED_BYTES or h!=EXPECTED_SHA256:
        raise ValueError("input not exact frozen #422")
    with zipfile.ZipFile(path) as z:
        s=json.loads(z.read(STATE))
        report=json.loads(z.read(REPORT))
    if len(s["closed"]) !=105 or len(s["positions"]) or len(s["isolated_positions"]) !=24:
        raise ValueError("denominator mismatch")
    rows=[]
    for n,c in enumerate(s["closed"],1):
        key=c["key"]; entry=c["entry_quote_ts"]; end=c["exit_quote_ts"]; units=c["units"]
        hist=[x for x in s["history"].get(key,[]) if x.get("key")==key and isinstance(x.get("ts"),(int,float)) and isinstance(x.get("price"),(int,float)) and x["price"]>0]
        pre=[x["ts"] for x in hist if x["ts"]<=entry]
        # Entry quote in frozen ledger counts as one quote, never invent a preceding quote.
        cadence=evaluate_entry_evidence(key=key,units=units,now=entry,observed_times=pre+[entry])
        # Intrapositional gaps computed only over known observation timestamps (coverage of missing history is unknown).
        dur=sorted(set([entry,end]+[x["ts"] for x in hist if entry<=x["ts"]<=end]+[c["previous_quote_ts"]] if c.get("previous_quote_ts") is not None and entry<=c["previous_quote_ts"]<=end else [entry,end]+[x["ts"] for x in hist if entry<=x["ts"]<=end]))
        largest=max((b-a for a,b in zip(dur,dur[1:])),default=0)
        cause=classify(c)
        stop=str(c["exit_reason"]).startswith("stop_")
        is_gap=(cause in ("monitoring_blindness","blind_luck_censored"))
        # For BRO, first known observed stop crossing is the prior quote already below stop, not the later recovery.
        stop_observed=c["observed_move_pct"]
        intent_ts=end
        if cause=="liquidity_retention":
            intent_ts=c["previous_quote_ts"];stop_observed=pct(c["previous_quote_price"],c["entry_price"])
        guard=evaluate_exit(key=key,units=units,now=intent_ts,observed_move_pct=stop_observed,known_gap=is_gap) if stop else None
        a=c.get("shadow_exit_audit") or {}
        rows.append(dict(index=n,symbol=c["symbol"],key=key,entry_at=c["entry_at"],exit_at=c["exit_at"],
            entry_quote_ts=entry,exit_quote_ts=end,size_units=units,entry_price=c["entry_price"],
            previous_quote_price=c.get("previous_quote_price"),previous_quote_ts=c.get("previous_quote_ts"),previous_move_pct=pct(c.get("previous_quote_price"),c["entry_price"]),
            reported_exit_price=c["exit_price"],exit_liquidity_usd=c.get("exit_liquidity_usd"),
            first_low_liquidity_usd=a.get("first_low_liquidity_usd"),first_low_liquidity_ts=a.get("first_low_liquidity_ts"),liquidity_recovery_ts=a.get("first_liquidity_recovery_ts"),
            exit_reason=c["exit_reason"],observed_indicative_move_pct=c["observed_move_pct"],observed_indicative_pnl_eur=c["pnl_eur"],historical_route_status=c.get("route_status"),historical_execution_verified=c.get("execution_verified"),
            final_quote_gap_s=c.get("quote_gap_seconds"),longest_interval_between_available_snapshots_s=round(largest,2),history_snapshots=len(hist),history_preentry_count=len(pre),
            historical_excessive_stop=stop and c["observed_move_pct"]<EXCESS_PCT,diagnostic_cause=cause,
            retrospective_cadence_evidence=cadence["cadence_reason"],retrospective_route_evidence=cadence["route_reason"],hypothetical_entry_gate="blocked",
            replay_stop_intent=bool(guard and guard["stop_intent"]),first_proven_crossing_or_final_observation_ts=intent_ts if stop else None,
            stop_not_held_by_min_liquidity=bool(guard and guard["held_by_min_liquidity"] is False),replay_exit_classification="censored",
            replay_exit_reason="monitoring_gap" if is_gap else "no_historical_exact_size_route",counterfactual_excessive_stop=None,counterfactual_net_eur=None))
    stops=[r for r in rows if r["exit_reason"].startswith("stop_")]
    excess=[r for r in stops if r["historical_excessive_stop"]]
    if len(stops)!=66 or len(excess)!=39:raise ValueError("frozen stop denominator mismatch")
    summary=dict(input_sha256=h,input_bytes=len(raw),closed=105,stops=len(stops),historical_excessive_stops=len(excess),historical_excess_pct=round(100*len(excess)/len(stops),2),historical_verified_exits=sum(r["historical_execution_verified"] is True for r in rows),
        cash_eur=s["cash"],historical_indicative_realized_eur=sum(c["pnl_eur"] for c in s["closed"]),active=len(s["positions"]),isolated=len(s["isolated_positions"]),
        historic_stop_causes=dict(Counter(r["diagnostic_cause"] for r in stops)),historic_excessive_stop_causes=dict(Counter(r["diagnostic_cause"] for r in excess)),
        hypothetical_entry_blocked=105,retrospective_cadence_evidence=dict(Counter(r["retrospective_cadence_evidence"] for r in rows)),replay_verified_simulable=0,replay_censored=105,corrected_excessive_stops=None,
        corrected_excessive_denominator=66,replay_stop_intents=sum(r["replay_stop_intent"] for r in rows),replay_stops_held_for_min_liquidity=0,
        operational_acceptance="NOT_DEMONSTRATED",published_422_entries=len(report.get("entries",[])),
        limits=["No historical exact-size executable route/fees/impact/slippage; all counterfactual proceeds unknown.", "Incomplete retained history; longest interval between available snapshots is not a measurement of actual polling coverage.", "No new positions, no ledger changes, no live sample; 0/105 verifiable does not imply 105 failed market sales."])
    return summary,rows

def main():
    p=argparse.ArgumentParser()
    p.add_argument("zip");p.add_argument("outdir")
    a=p.parse_args()
    summary,rows=replay(a.zip)
    out=Path(a.outdir);out.mkdir(parents=True,exist_ok=True)
    (out/"exit_replay_summary.json").write_text(json.dumps(summary,indent=2,ensure_ascii=False)+"\n")
    with (out/"exit_replay_105.csv").open("w",newline="") as fp:
        w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    cases=[r for r in rows if r["symbol"] in {"XEXE","BITCOINU","BRO","ATTENTION"}]
    (out/"exit_replay_control_cases.json").write_text(json.dumps(cases,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps(summary,indent=2,ensure_ascii=False))

if __name__=="__main__":
    main()
