import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone

import watchdog as w

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc).timestamp()
RUN = {"id": 51539005121, "run_number": 381, "created_at": "2026-12-24T07:46:40Z",
       "head_branch": "main", "workflow_id": w.WORKFLOW_ID, "status": "completed",
       "conclusion": "success", "head_sha": "pinned"}
SKIP = {**RUN, "id": 51540712680, "run_number": 382, "created_at": "2026-12-24T07:57:48Z",
        "conclusion": "skipped"}
JOB = {"name": "paper2", "conclusion": "success", "completed_at": "2026-12-24T07:57:54Z"}
ART = {"id": 17748723238, "name": w.ARTIFACT, "expired": False, "created_at": "2026-12-24T07:57:51Z",
       "size_in_bytes": 284684, "digest": "sha256:" + "0"*64,
       "workflow_run": {"id": RUN["id"], "head_branch": "main", "head_sha": RUN["head_sha"]}}


class Fake:
    def __init__(self):
        self.wf = {"id": w.WORKFLOW_ID, "path": w.WORKFLOW_PATH, "state": "active"}
        self.runs = [deepcopy(SKIP), deepcopy(RUN)]
        self.jobs = [deepcopy(JOB)]
        self.artifacts = [deepcopy(ART)]
        self.active = None
        self.posts = 0
        self.fail_post = False
        self.fail_read = False

    def __call__(self, path, *, dispatch=False):
        if dispatch:
            assert path == w.BASE + "/dispatches"
            self.posts += 1
            if self.fail_post:
                raise TimeoutError()
            return None
        if self.fail_read:
            raise TimeoutError()
        if path == w.BASE:
            return self.wf
        if "status=" in path:
            return {"workflow_runs": [RUN] if self.active and f"status={self.active}" in path else [],
                    "total_count": int(bool(self.active and f"status={self.active}" in path))}
        if path.startswith(w.BASE + "/runs?"):
            return {"workflow_runs": self.runs, "total_count": len(self.runs)}
        if "/jobs?" in path:
            return {"jobs": self.jobs, "total_count": len(self.jobs)}
        if "/artifacts?" in path:
            return {"artifacts": self.artifacts, "total_count": len(self.artifacts)}
        raise AssertionError(path)


class Tests(unittest.TestCase):
    def setUp(self):
        self.api = Fake()

    def inspect(self):
        return w.inspect(self.api, NOW)

    def test_dec24_gap_skip_not_effective(self):
        r = self.inspect()
        self.assertEqual(r["action"], "RECOVERY_CANDIDATE")
        self.assertEqual(r["source_run_number"], 381)
        self.assertEqual(self.api.posts, 0)

    def test_recent(self):
        self.api.jobs[0]["completed_at"] = "2026-12-24T11:50:00Z"
        self.assertEqual(self.inspect()["reason"], "recent_effective_run")

    def test_pending_all_statuses(self):
        for status in w.NONTERMINAL:
            self.api.active = status
            self.assertEqual(self.inspect()["action"], "WAIT")

    def test_wrong_workflow(self):
        self.api.wf["state"] = "disabled_manually"
        self.assertEqual(self.inspect()["action"], "BLOCK")

    def test_success_without_effective_job(self):
        self.api.jobs[0]["conclusion"] = "skipped"
        self.assertEqual(self.inspect()["action"], "BLOCK")

    def test_no_artifact(self):
        self.api.artifacts = []
        self.assertEqual(self.inspect()["action"], "BLOCK")

    def test_newer_wrong_artifact(self):
        newer = deepcopy(ART)
        newer["id"] += 1
        newer["workflow_run"]["id"] += 1
        self.api.artifacts.append(newer)
        self.assertEqual(self.inspect()["reason"], "newest_artifact_provenance_mismatch")

    def test_bad_digest(self):
        self.api.artifacts[0]["digest"] = None
        self.assertEqual(self.inspect()["reason"], "artifact_metadata_incomplete")

    def test_bad_hex_digest(self):
        self.api.artifacts[0]["digest"] = "sha256:" + "z"*64
        self.assertEqual(self.inspect()["reason"], "artifact_metadata_incomplete")

    def test_pagination_all_pages(self):
        older = []
        for i in range(101):
            a = deepcopy(ART)
            a["id"] -= i + 1
            a["created_at"] = "2026-12-23T07:57:51Z"
            older.append(a)
        all_artifacts = older + [deepcopy(ART)]
        base = self.api
        def call(path, **kw):
            if "/artifacts?" in path:
                p = int(path.rsplit("page=", 1)[1])
                return {"artifacts": all_artifacts[(p-1)*100:p*100], "total_count": len(all_artifacts)}
            return base(path, **kw)
        self.assertEqual(w.inspect(call, NOW)["artifact_id"], ART["id"])

    def test_incomplete_pagination_block(self):
        base = self.api
        def call(path, **kw):
            if "/artifacts?" in path:
                return {"artifacts": self.api.artifacts, "total_count": 101}
            return base(path, **kw)
        self.assertEqual(w.inspect(call, NOW)["reason"], "incomplete_artifact_history")

    def test_race_before_post(self):
        base = self.api
        calls = 0
        def call(path, **kw):
            nonlocal calls
            if path == w.BASE:
                calls += 1
                if calls > 1:
                    base.active = "queued"
            return base(path, **kw)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(w.dispatch_once(d, call, NOW)["reason"], "state_changed_before_dispatch")
            self.assertEqual(base.posts, 0)

    def test_expired_artifact(self):
        self.api.artifacts[0]["expired"] = True
        self.assertEqual(self.inspect()["action"], "BLOCK")

    def test_future_timestamp(self):
        self.api.jobs[0]["completed_at"] = "2026-12-24T12:01:00Z"
        self.assertEqual(self.inspect()["action"], "BLOCK")

    def test_dispatch_once(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(w.dispatch_once(d, self.api, NOW)["action"], "DISPATCH_REQUEST_ACCEPTED")
            self.assertEqual(w.dispatch_once(d, self.api, NOW)["reason"], "recovery_already_attempted")
            self.assertEqual(self.api.posts, 1)

    def test_timeout_not_retried(self):
        self.api.fail_post = True
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(w.dispatch_once(d, self.api, NOW)["action"], "DISPATCH_UNCONFIRMED")
            self.assertEqual(w.dispatch_once(d, self.api, NOW)["reason"], "recovery_already_attempted")
            self.assertEqual(self.api.posts, 1)

    def test_read_failure_never_dispatches(self):
        self.api.fail_read = True
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(TimeoutError):
                w.dispatch_once(d, self.api, NOW)
            self.assertEqual(self.api.posts, 0)


if __name__ == "__main__":
    unittest.main()
