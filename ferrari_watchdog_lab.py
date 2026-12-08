"""Read-only PAPER watchdog classification; never triggers workflows."""
from datetime import datetime, timezone

def timestamp(value):
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone required")
    return dt

def diagnose(runs, now, max_gap=1800, max_runtime=1200):
    """Runs must include verified engine job status, not workflow status alone."""
    now=timestamp(now)
    eligible=[r for r in runs if r.get("branch")=="main" and
              (r.get("event")=="schedule" or
               (r.get("event")=="workflow_run" and r.get("automatic_origin") is True))]
    completed=[r for r in eligible if r.get("engine")=="success" and r.get("engine_completed_at")]
    last=max(completed,key=lambda r:timestamp(r["engine_completed_at"]),default=None)
    gap=(now-timestamp(last["engine_completed_at"])).total_seconds() if last else None
    if gap is not None and gap<0:
        raise ValueError("Future completion")
    newest=max(eligible,key=lambda r:timestamp(r["created_at"]),default=None)
    if newest is None:
        status="NO_VERIFIED_AUTOMATIC_RUN"
    elif newest.get("engine") in ("failure","timed_out","cancelled"):
        status="ENGINE_FAILURE"
    elif newest.get("status") in ("queued","pending","in_progress"):
        age=(now-timestamp(newest["created_at"])).total_seconds()
        status="RUN_STALLED" if age>max_runtime else "RUN_PENDING"
    elif gap is None:
        status="NO_VERIFIED_ENGINE_SUCCESS"
    elif gap>max_gap:
        status="COVERAGE_GAP"
    else:
        status="HEALTHY"
    return {"status":status,"last_engine_run":last.get("id") if last else None,
            "gap_seconds":gap,"coverage_status":("UNKNOWN" if gap is None else "GAP" if gap>max_gap else "WITHIN_LIMIT"),"newest_run":newest.get("id") if newest else None,
            "paper_only":True}
