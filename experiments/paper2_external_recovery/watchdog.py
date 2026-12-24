"""External PAPER2 scheduler recovery. Read-only unless --dispatch is explicit."""
import argparse
import datetime as dt
import fcntl
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import time

REPO = "Ibangarrido/Fomo-Brain"
WORKFLOW_ID = 410651027
WORKFLOW_PATH = ".github/workflows/brain_clean_v1_paper2_continue.yml"
ARTIFACT = "brain-clean-v1-paper2-state"
BASE = f"repos/{REPO}/actions/workflows/{WORKFLOW_ID}"
MIN_GAP = 30 * 60  # recovery threshold, NOT continuous quote coverage
NONTERMINAL = ("queued", "in_progress", "waiting", "requested", "pending")


def gh_api(endpoint, *, dispatch=False):
    args = ["gh", "api", "--hostname", "github.com", endpoint]
    if dispatch:
        args += ["--method", "POST", "-f", "ref=main"]
    p = subprocess.run(args, capture_output=True, text=True, timeout=30, check=True)
    if dispatch:
        return None
    return json.loads(p.stdout)


def timestamp(value):
    t = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timezone missing")
    return t.timestamp()


def items(payload, key):
    rows = payload[key]
    count = payload["total_count"]
    if not isinstance(rows, list) or type(count) is not int or count < len(rows):
        raise ValueError("invalid GitHub collection")
    return rows, count


def inspect(api=gh_api, now=None):
    """No mutation. Unknown/malformed data raises, never authorizes dispatch."""
    if now is None:
        now = time.time()
    wf = api(BASE)
    if wf["id"] != WORKFLOW_ID or wf["path"] != WORKFLOW_PATH or wf["state"] != "active":
        return {"action": "BLOCK", "reason": "workflow_not_active_or_identity_mismatch"}
    # A globally scheduled run could coexist with manual recovery. Check all
    # nonterminal statuses just before the POST; workflow concurrency is still
    # necessary because there is no atomic read+dispatch operation.
    for status in NONTERMINAL:
        rows, total = items(api(f"{BASE}/runs?branch=main&status={status}&per_page=1"), "workflow_runs")
        if total or rows:
            return {"action": "WAIT", "reason": "run_pending_or_running", "status": status}
    rows, _ = items(api(f"{BASE}/runs?branch=main&per_page=50"), "workflow_runs")
    if not rows:
        return {"action": "BLOCK", "reason": "no_run_history"}
    effective = None
    for run in sorted(rows, key=lambda r: (timestamp(r["created_at"]), r["id"]), reverse=True):
        if run["head_branch"] != "main" or run["workflow_id"] != WORKFLOW_ID:
            return {"action": "BLOCK", "reason": "unexpected_run_identity"}
        if run["status"] != "completed":
            return {"action": "WAIT", "reason": "run_pending_or_running"}
        if run["conclusion"] != "success":
            continue
        jobs, total = items(api(f"repos/{REPO}/actions/runs/{run['id']}/jobs?per_page=100"), "jobs")
        if total != len(jobs):
            return {"action": "BLOCK", "reason": "incomplete_jobs"}
        paper = [j for j in jobs if j["name"] == "paper2" and j["conclusion"] == "success"]
        if len(paper) == 1 and paper[0]["completed_at"]:
            effective = (run, paper[0])
            break
        if len(paper) > 1:
            return {"action": "BLOCK", "reason": "ambiguous_effective_job"}
    if effective is None:
        return {"action": "BLOCK", "reason": "no_effective_run_in_history"}
    run, job = effective
    age = now - timestamp(job["completed_at"])
    if age < 0:
        return {"action": "BLOCK", "reason": "future_completion"}
    result = {"source_run": run["id"], "source_run_number": run["run_number"], "gap_s": round(age, 1)}
    if age < MIN_GAP:
        return {**result, "action": "WAIT", "reason": "recent_effective_run"}
    # The exact authorized state must exist and be the newest live matching artifact.
    artifacts = []
    expected = None
    for page in range(1, 101):
        batch, total = items(api(f"repos/{REPO}/actions/artifacts?name={ARTIFACT}&per_page=100&page={page}"), "artifacts")
        if expected is None:
            expected = total
        if total != expected:
            return {**result, "action": "BLOCK", "reason": "artifact_history_changed"}
        artifacts.extend(batch)
        if len(artifacts) >= expected:
            break
        if len(batch) < 100:
            return {**result, "action": "BLOCK", "reason": "incomplete_artifact_history"}
    if len(artifacts) != expected or len({a["id"] for a in artifacts}) != expected:
        return {**result, "action": "BLOCK", "reason": "incomplete_artifact_history"}
    if not artifacts:
        return {**result, "action": "BLOCK", "reason": "no_state_artifact"}
    valid = [a for a in artifacts if a["name"] == ARTIFACT and not a["expired"]]
    if not valid:
        return {**result, "action": "BLOCK", "reason": "no_live_state_artifact"}
    latest = max(valid, key=lambda a: (timestamp(a["created_at"]), a["id"]))
    wr = latest["workflow_run"]
    if wr["id"] != run["id"] or wr["head_branch"] != "main" or wr["head_sha"] != run["head_sha"]:
        return {**result, "action": "BLOCK", "reason": "newest_artifact_provenance_mismatch"}
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", str(latest.get("digest"))) or latest.get("size_in_bytes", 0) <= 0:
        return {**result, "action": "BLOCK", "reason": "artifact_metadata_incomplete"}
    return {**result, "action": "RECOVERY_CANDIDATE", "reason": "effective_gap",
            "artifact_id": latest["id"], "artifact_digest": latest["digest"]}


def dispatch_once(directory, api=gh_api, now=None):
    """One attempt per exact source run, even if POST outcome is ambiguous."""
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / "dispatch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"action": "WAIT", "reason": "local_watchdog_busy"}
        result = inspect(api, now)
        if result["action"] != "RECOVERY_CANDIDATE":
            return result
        marker = directory / f"attempt-{result['source_run']}.json"
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return {**result, "action": "BLOCK", "reason": "recovery_already_attempted"}
        with os.fdopen(fd, "w") as out:
            json.dump({**result, "attempt_recorded_at": time.time()}, out)
            out.flush()
            os.fsync(out.fileno())
        # Recheck after journaling; an automatic run may have arrived meanwhile.
        fresh = inspect(api, now)
        if fresh != result:
            return {**result, "action": "BLOCK", "reason": "state_changed_before_dispatch"}
        # No retry on timeout or error: the remote may have accepted the POST.
        try:
            api(BASE + "/dispatches", dispatch=True)
        except Exception as exc:
            return {**result, "action": "DISPATCH_UNCONFIRMED", "reason": type(exc).__name__}
        return {**result, "action": "DISPATCH_REQUEST_ACCEPTED",
                "reason": "request_only_not_execution_not_continuity"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dispatch", action="store_true",
                        help="Request one manual PAPER2 run; not a continuity certificate")
    parser.add_argument("--state-dir", help="Dedicated local watchdog journal (required with --dispatch)")
    args = parser.parse_args()
    if args.dispatch and not args.state_dir:
        parser.error("--dispatch requires --state-dir")
    try:
        result = dispatch_once(args.state_dir) if args.dispatch else inspect()
    except Exception as exc:
        result = {"action": "BLOCK", "reason": type(exc).__name__}
    print(json.dumps({"mode": "PAPER ONLY", **result}, sort_keys=True))
    return 2 if result["action"] in {"BLOCK", "DISPATCH_UNCONFIRMED"} else 0


if __name__ == "__main__":
    sys.exit(main())
