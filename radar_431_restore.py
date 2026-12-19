"""GitHub Actions only: download the pinned #298 and previous shadow output.

Uses the runner's read-only GH_TOKEN via gh. Does not dispatch anything,
alter repository state, or download a latest production ledger.
"""
import hashlib
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

REPO = "Ibangarrido/Fomo-Brain"
BRANCH = "experimental/paper2-radar-431"
WORKFLOW = ".github/workflows/paper2_radar_431_shadow.yml"


def api(path):
    return json.loads(subprocess.check_output(["gh","api",path], timeout=30))


def get_archive(artifact, path, expected_digest):
    with open(path, "wb") as target:
        subprocess.run(["gh","api",f"repos/{REPO}/actions/artifacts/{artifact}/zip"],
                       stdout=target, check=True, timeout=60)
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected_digest:
        raise RuntimeError("Archive digest mismatch")


def main():
    if os.environ.get("GITHUB_REPOSITORY") != REPO or os.environ.get("GITHUB_REF_NAME") != BRANCH:
        raise RuntimeError("Wrong repo/branch")
    config = json.loads(Path("radar_431_stage.json").read_text())
    stage = config["stage"]
    if stage not in (1, 2, 3):
        raise RuntimeError("Invalid stage")
    work = Path("radar-shadow-input")
    work.mkdir(exist_ok=True)
    get_archive(17320704531, work/"source.zip", "ccf4b080e8b81b9c9e34ee5b9a16daaaeded54d0e1137954a093387507a88961")
    if stage == 1:
        return
    sha = config["previous_sha"]
    deadline = time.monotonic() + 1200
    while time.monotonic() < deadline:
        reply = api(f"repos/{REPO}/actions/runs?head_sha={sha}&event=push&per_page=30")
        runs = [r for r in reply["workflow_runs"] if r["head_sha"] == sha and r["head_branch"] == BRANCH
                and r["path"].split("@")[0] == WORKFLOW]
        if len(runs) > 1:
            raise RuntimeError("Ambiguous predecessor runs")
        if runs and runs[0]["status"] == "completed":
            run = runs[0]
            if run["conclusion"] != "success":
                raise RuntimeError("Predecessor did not complete successfully: " + run["conclusion"])
            artifacts = api(f"repos/{REPO}/actions/runs/{run['id']}/artifacts")["artifacts"]
            matching = [a for a in artifacts if a["name"] == f"paper2-radar-431-shadow-{run['id']}" and not a["expired"]]
            if len(matching) != 1:
                raise RuntimeError("Missing or ambiguous predecessor artifact")
            artifact = matching[0]
            digest = artifact["digest"]
            if not digest.startswith("sha256:"):
                raise RuntimeError("No SHA-256 for predecessor artifact")
            get_archive(artifact["id"], work/"previous.zip", digest.split(":",1)[1])
            with zipfile.ZipFile(work/"previous.zip") as z:
                data = z.read("shadow_report.json")
            (work/"previous.json").write_bytes(data)
            print("Verified predecessor", run["id"], sha, digest, flush=True)
            return
        print("Waiting for preceding shadow stage", sha, flush=True)
        time.sleep(15)
    raise TimeoutError("Preceding stage not completed within 20 minutes")


if __name__ == "__main__":
    main()
