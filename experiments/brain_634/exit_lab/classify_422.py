"""Replay a pinned historical archive, using only observations visible in that file."""
import argparse
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path
import zipfile
from decimal import Decimal
from prior_frozen_exit_guard import finite_number, STOP_PCT, EXCESS_PCT, MAX_AGE

SHA = "09cb5b5fbef01000bd101a7a0899ceb1cb912c2589634ffe1b3d0106084102f2"
BYTES = 313915
RUN = "51993742129"
STATE = "brain_clean_v1_paper2_state.json"
REPORT = "brain_clean_v1_paper2_report.json"

def pct(mark, entry):
    if not (finite_number(mark) and finite_number(entry) and mark > 0 and entry > 0):
        return None
    return (Decimal(str(mark))/Decimal(str(entry))-1)*100

def classify(row):
    """Diagnose observational patterns without claiming actual causality."""
    entry, prev, end = [row.get(k) for k in ("entry_quote_ts","previous_quote_ts","exit_quote_ts")]
    prev_move = pct(row.get("previous_quote_price"),row.get("entry_price"))
    move = row.get("observed_move_pct")
    gap = row.get("quote_gap_seconds")
    a = row.get("shadow_exit_audit") or {}
    lo, hi, low = [a.get(k) for k in ("first_low_liquidity_ts","first_liquidity_recovery_ts","first_low_liquidity_usd")]
    timeline_ok = (all(finite_number(x) for x in (entry,prev,end,gap))
                   and entry <= prev < end and abs((end-prev)-gap) <= .011)
    cause, detail = "unknown", "insufficient_or_inconsistent_retained_observations"
    if timeline_ok and prev_move is not None and finite_number(move) and move <= STOP_PCT:
        if (prev_move <= STOP_PCT and all(finite_number(x) for x in (lo,hi,low))
                and entry <= lo <= prev < hi <= end and 0 <= low < 10000):
            cause, detail = "liquidity_retention_consistent","prior_stop_within_audited_low_liquidity_interval"
        elif gap > MAX_AGE:
            cause, detail = "monitoring_blindness_pattern","retained_final_observation_gap_over_120s"
        elif 0 < gap <= MAX_AGE and prev_move > STOP_PCT:
            cause, detail = "sampled_jump_pattern","stop_crossed_between_retained_marks_within_120s"
    return dict(pattern=cause, rationale=detail,
                previous_move_pct=str(prev_move) if prev_move is not None else None,
                final_gap_s=gap, timeline_consistent=timeline_ok,
                first_low_liquidity_ts=lo, first_low_liquidity_usd=low, liquidity_recovery_ts=hi,
                actual_causality_verified=False)

def replay(path):
    raw=Path(path).read_bytes()
    if len(raw)!=BYTES or hashlib.sha256(raw).hexdigest()!=SHA:
        raise ValueError("archive_hash_or_size_mismatch")
    with zipfile.ZipFile(path) as z:
        state=json.loads(z.read(STATE)); report=json.loads(z.read(REPORT))
    if (str(report["run"]["id"])!=RUN or len(state["closed"])!=105 or len(state["positions"])!=0
            or len(state["isolated_positions"])!=24):
        raise ValueError("frozen_denominator_mismatch")
    rows=[]
    for n,c in enumerate(state["closed"],1):
        stop=c["exit_reason"].startswith("stop_")
        excessive=stop and c["observed_move_pct"]<EXCESS_PCT
        diag=classify(c) if stop else dict(pattern="target_no_protection_claim",rationale="no_stop_in_retained_closure",
                     previous_move_pct=None,final_gap_s=c.get("quote_gap_seconds"),timeline_consistent=None,
                     first_low_liquidity_ts=None, first_low_liquidity_usd=None,liquidity_recovery_ts=None,
                     actual_causality_verified=False)
        hist=state["history"].get(c["key"],[])
        start,end=c["entry_quote_ts"],c["exit_quote_ts"]
        times=sorted(set([start,end,c["previous_quote_ts"]]+[x["ts"] for x in hist
                        if x.get("key")==c["key"] and finite_number(x.get("ts")) and start<=x["ts"]<=end]))
        max_gap=max((b-a for a,b in zip(times,times[1:])),default=0)
        if not stop and max_gap>MAX_AGE:
            diag["pattern"]="target_sparse_history_censored"
            diag["rationale"]="target_after_retained_observation_gap_not_proof_of_protection"
        rows.append(dict(index=n,symbol=c["symbol"],key=c["key"],exit_reason=c["exit_reason"],
                         historical_stop=stop,historical_excessive_stop=excessive,
                         historical_indicative_move_pct=c["observed_move_pct"],historical_indicative_pnl_eur=c["pnl_eur"],
                         longest_retained_interval_s=max_gap,route_historical=c.get("route_status"),
                         **diag, historical_execution_verified=c.get("execution_verified"),
                         counterfactual_execution_verified=False, counterfactual_proceeds_eur=None,
                         counterfactual_excessive_stop=None))
    stops=[r for r in rows if r["historical_stop"]]
    excess=[r for r in stops if r["historical_excessive_stop"]]
    if (len(stops),len(excess))!=(66,39): raise ValueError("frozen_stop_denominator_mismatch")
    return dict(input_sha256=SHA,closed=len(rows),historical_stops=len(stops),historical_excessive_stops=len(excess),
                historical_excessive_pct=100*len(excess)/len(stops),
                historical_excess_patterns=dict(Counter(r["pattern"] for r in excess)),
                historical_stop_patterns=dict(Counter(r["pattern"] for r in stops)),
                historical_verified_exits=sum(r["historical_execution_verified"] is True for r in rows),
                actual_causality_verified=0,counterfactual_verified_exits=0,counterfactual_censored=105,
                counterfactual_excessive_stops=None,counterfactual_pnl_eur=None,entries=0,funds_eur=0),rows

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("archive");p.add_argument("output")
    a=p.parse_args();summary,rows=replay(a.archive);out=Path(a.output);out.mkdir(exist_ok=True,parents=True)
    (out/"classification_summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    for name,subset in (("classification_105.csv",rows),("excessive_39.csv",[r for r in rows if r["historical_excessive_stop"]])):
        with (out/name).open("w",newline="") as fp:
            wr=csv.DictWriter(fp,fieldnames=list(rows[0]));wr.writeheader();wr.writerows(subset)
    print(json.dumps(summary,indent=2))
if __name__=="__main__":main()
