"""Reproduce the 4+3+1 regression on an exact, external PAPER2 #266 ZIP.
Usage: python replay_tracking_priority_266.py /path/to/PAPER2-266.zip
Read-only, offline, no state writes, no quotes/fills asserted.
"""
import argparse
import copy
from datetime import datetime
import hashlib
import io
import json
from pathlib import Path
import zipfile
import brain_clean_v1 as brain

SHA256 = "a4d29129e5cbab6e4a69935cfeae5d9eacc2b7ec30a1dbc0c8a58b919f72bf1e"

def inspect(path):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Not the exact original PAPER2 #266 archive")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        state = json.loads(archive.read("brain_clean_v1_paper2_state.json"))
        report = json.loads(archive.read("brain_clean_v1_paper2_report.json"))
    now = datetime.fromisoformat(report["at"]).timestamp()
    assert len(state["positions"]) == 0
    assert len(state["isolated_positions"]) == 15
    before = copy.deepcopy(state)
    seen_watch, seen_iso = set(), set()
    rows = []
    for cycle in range(1, 16):
        selected = brain.tracking_priority(state, now=now)
        cov = state["tracking_coverage"]
        assert cov["pending_watch_contracts"] == 63
        assert len(cov["selected_active_contracts"]) == 0
        assert len(cov["selected_watch_contracts"]) == 7
        assert len(cov["selected_isolated_contracts"]) == 1
        assert len(selected) == len(set(selected)) == 8
        seen_watch.update(cov["selected_watch_contracts"])
        seen_iso.update(cov["selected_isolated_contracts"])
        rows.append({"cycle": cycle, "selected_watch": len(cov["selected_watch_contracts"]),
                     "selected_isolated": len(cov["selected_isolated_contracts"]),
                     "unique_watch_cumulative": len(seen_watch),
                     "unique_isolated_cumulative": len(seen_iso)})
        if cycle == 9:
            assert len(seen_watch) == 63
        state = json.loads(json.dumps(state))
    assert len(seen_iso) == 15
    # Compare every original field except the selector's own persisted metadata.
    mutable = {"watch_cursor", "isolated_cursor", "tracking_coverage"}
    assert {k: v for k, v in state.items() if k not in mutable} == {
        k: v for k, v in before.items() if k not in mutable}
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == SHA256
    return {"artifact_sha256": SHA256, "data_time_utc": report["at"], "cash": state["cash"],
            "closed": len(state["closed"]), "realized": sum(x["pnl_eur"] for x in state["closed"]),
            "ledger_unchanged": True, "quote_verification": "NOT_TESTED",
            "polls": rows}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip")
    print(json.dumps(inspect(parser.parse_args().zip), indent=2))
