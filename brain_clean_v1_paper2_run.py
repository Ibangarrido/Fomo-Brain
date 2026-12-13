"""Run the existing Clean V1 engine against PAPER2 only; never bootstrap on a run."""
import json
import os
import brain_clean_v1 as brain
import brain_clean_v1_paper2 as paper2

REPORT_FILE = "brain_clean_v1_paper2_report.json"

def verify_run_identity(source_run, current_run):
    """Never replay an already persisted PAPER2 run or accept absent run IDs."""
    if not source_run or not current_run:
        raise RuntimeError("Missing PAPER2 source/current run ID")
    if str(source_run) == str(current_run):
        raise RuntimeError("PAPER2 replay detected: source and current run are identical")


def run():
    state = paper2.load_existing()
    previous = state.get("last_run")
    expected = os.environ.get("PAPER2_SOURCE_RUN")
    verify_run_identity(expected, os.environ.get("GITHUB_RUN_ID"))
    if previous:
        if str(previous.get("id")) != expected:
            raise RuntimeError("PAPER2 restored run provenance mismatch")
    elif (expected != os.environ.get("PAPER2_BOOTSTRAP_RUN")
          or os.environ.get("PAPER2_SOURCE_WORKFLOW") != "brain_clean_v1_paper2_bootstrap.yml"):
        raise RuntimeError("Unverified PAPER2 bootstrap provenance")
    brain.STATE_FILE = paper2.STATE_FILE
    brain.REPORT_FILE = REPORT_FILE
    brain.load_state = lambda path=None: paper2.load_existing()
    original_step = brain.step
    from paper2_stranded_positions import (quarantine_persistent_low_liquidity,
        quarantine_persistent_missing_quotes)
    def paper2_step(state, samples, now=None):
        report = original_step(state, samples, now)
        quarantined = quarantine_persistent_low_liquidity(
            state, os.environ.get("GITHUB_RUN_ID"), samples,
            now if now is not None else __import__("time").time())
        quarantined += quarantine_persistent_missing_quotes(
            state, samples, os.environ.get("GITHUB_RUN_ID"),
            now if now is not None else __import__("time").time())
        if quarantined:
            report["paper2_quarantined_keys"] = quarantined
            report["open_positions"] = len(state["positions"])
            report["quarantine_note"] = (
                "PAPER2 bookkeeping only: two independently observed runs; no sale, "
                "no proceeds and no verified executable route")
        return report
    # Keep active positions first and reserve discovery capacity.
    original_tracking = brain.tracking_priority
    def paper2_tracking(state, now=None):
        isolated = state.get("isolated_positions", {})
        # Isolated positions remain in the ledger and are audited separately.
        # Rotate at most two isolated contracts through unused tracking slots.
        view = dict(state)
        view["isolated_positions"] = {}
        selected = original_tracking(view, now)
        state["watch_cursor"] = view["watch_cursor"]
        state["tracking_coverage"] = view["tracking_coverage"]
        addresses = sorted({k.split(":", 1)[0] for k in isolated} - set(selected))
        cursor = state.get("isolated_tracking_cursor", 0)
        count = min(2, 8 - len(selected), len(addresses))
        extra = [addresses[(cursor+i) % len(addresses)] for i in range(count)]
        state["isolated_tracking_cursor"] = (cursor+count) % len(addresses) if addresses else 0
        selected = selected + extra
        state["tracking_coverage"]["requested_contracts"] = selected
        state["tracking_coverage"]["selected_isolated_contracts"] = extra
        return selected
    brain.tracking_priority = paper2_tracking
    brain.step = paper2_step
    try:
        brain.main()
    finally:
        brain.step = original_step
        brain.tracking_priority = original_tracking
    with open(REPORT_FILE, encoding="utf-8") as handle:
        report = json.load(handle)
    if report.get("run", {}).get("id") != os.environ.get("GITHUB_RUN_ID"):
        raise RuntimeError("PAPER2 report run provenance mismatch")
    if paper2.load_existing().get("last_run", {}).get("id") != os.environ.get("GITHUB_RUN_ID"):
        raise RuntimeError("PAPER2 state run provenance mismatch")

if __name__ == "__main__":
    run()
