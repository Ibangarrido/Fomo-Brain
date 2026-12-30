"""Case-level traceability, not accreditation. Original test bytes remain untouched."""
import csv
import json
import re
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
# Narrow overlaps only, with exact current test names and a distinction for each case.
BRIDGES={
 5: ("test_observer_integrated_samples_and_disk_identity", "Unique signature count and repeated notification; not the historical source_state/cohort contract."),
 6: ("test_disconnect_reconnect_gap_visible", "Visible gap interval; historical SQLite lifecycle API not exercised."),
 11: ("test_joint_actual_bytes_and_denominator", "PAPER, no execution or realized gains; no historical outcomes Markdown renderer."),
 13: ("test_actual_common_window_selection", "Common window classification; different sources and universe."),
 17: ("test_exact_decimal_gross_and_minimum_no_profit", "Unknown net despite gross; not historical cost threshold or policy."),
 19: ("test_wrong_raw_units", "Exact position raw size; not historical suggested EUR allocation."),
 20: ("test_unknown_and_bad_prices", "Unknown price fails closed; not same historical Evidence object."),
 22: ("test_subcap_no_borrow", "Global storage budget only; no P0 scheduler or queue quotas."),
 25: ("test_live_pipeline_with_fake_websocket_reconnect", "Mock reconnect; no exact backfill/resubscription order."),
 26: ("test_disconnect_reconnect_gap_visible", "Explicit gap in synthetic run; not clean-close server contract."),
 27: ("test_429_no_retry_or_fallback", "Censor EUR request on 429; not monthly trade-stream quota."),
 31: ("test_actual_common_window_selection", "Two-source reconciliation, no PumpDev creation baseline."),
 36: ("test_no_route_no_fx_call", "Missing route does not create EUR value; no legacy Portal baseline."),
 37: ("test_wrong_asset_never_sol", "Non-SOL output not converted; not legacy baseline merge order."),
 39: ("test_wrong_asset_never_sol", "No cross-asset conversion; no legacy horizon/outcome evaluator."),
 40: ("test_exact_decimal_gross_and_minimum_no_profit", "SOL lamport conversion verified; not curve reserve baseline.")
}
# The seven historical failing IDs remain highest priority, and their needed capability
# cannot be marked implemented by simply adapting an old fixture to a new test.
NEXT={
 4:"Recover explicit creation reserve/quote identity and baseline provenance.",
 12:"Implement and verify curve decoder/tracker against original binary fixture.",
 15:"Require explicit quote mint/decimals and exact raw reserve units.",
 21:"Design a bounded enrichment-cycle interface for curve + pair observations.",
 31:"Prove deterministic baseline with independent source provenance and arrival order.",
 38:"Implement exact curve scaling for quote decimals 6/8; no SOL default.",
 42:"Isolate invalid inherited pool per item without losing valid batch observations."
}
def build(historical, evidence):
    old=json.loads(Path(historical).read_text())
    rows=list(csv.DictReader((HERE.parent/"brain_634/historical/historical_mapping.csv").open()))
    if len(rows)!=42 or len(old["cases"])!=42:
        raise ValueError("fixed denominator violated")
    ids=[r["id_original_completo"] for r in rows]
    if len(set(ids))!=42 or [r["id"] for r in old["cases"]]!=ids:
        raise ValueError("original IDs mismatch")
    logs={p.name:p.read_text() for p in Path(evidence).glob("*.log") if p.name.startswith(("test_","regression_"))}
    out=[]
    for row, prior in zip(rows,old["cases"]):
        n=int(row["n"]); link=BRIDGES.get(n)
        found=[] if link is None else [name for name,log in logs.items()
            if "OK" in log.splitlines()[-1:] and re.search(r"^"+re.escape(link[0])+r" \(.*\) \.\.\. ok$",log,re.M)]
        if link and not found:
            raise ValueError("missing current passing evidence: "+link[0])
        out.append({"n":n,"original_id":prior["id"],"original_result_on_historical_rc2":prior["rc2_original"],
                    "accredited_637":False,"current_evidence":link[0] if link else None,
                    "current_logs":found,"scope":"PARTIAL_NOT_EQUIVALENCE" if link else "NO_NEW_EQUIVALENCE",
                    "difference":link[1] if link else prior["limit"],
                    "next":NEXT.get(n,prior["limit"])})
    return {"original_count":42,"historical_pass":old["original_pass"],
            "accredited_637":0,"current_partial_links":sum(bool(r["current_logs"]) for r in out),
            "historical_priority_failures":list(NEXT),"cases":out}
if __name__=="__main__":
    r=build(sys.argv[1],sys.argv[2])
    Path(sys.argv[3]).write_text(json.dumps(r,indent=2,ensure_ascii=False)+"\n")
    print("42 original IDs retained; historical",r["historical_pass"],"/42; partial current evidence",r["current_partial_links"],"; accredited 0/42")
