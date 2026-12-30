"""Offline diagnostic only. Never creates a Codespace or starts market observation.
Attestations are not account verification; operator and independent auditor must review originals.
"""
import json, shutil, sys, time
from pathlib import Path
FROZEN=json.loads(Path(__file__).with_name("frozen.json").read_bytes())
def assess(path, evidence=None):
    e=evidence or {}
    free=shutil.disk_usage(path).free
    checks={
        "approved_named_host": e.get("approved_named_host") is True,
        "account_quota_verified":e.get("account_quota_verified") is True,
        "billing_hard_stop_verified":e.get("billing_hard_stop_verified") is True,
        "compute_margin_verified":e.get("compute_margin_verified") is True,
        "storage_margin_verified":e.get("storage_margin_verified") is True,
        "network_read_only_verified":e.get("network_read_only_verified") is True,
        "disk_headroom":free >= FROZEN["max_hour_projection_bytes"]*2,
        "operator_present":e.get("operator_present") is True,
    }
    return dict(checks=checks,free_bytes=free,attestations_complete=all(checks.values()),
        live_authorized=False,gate_pass=False,reason="Not an account verifier; require manual review; no live runner invoked",
        duration_seconds=FROZEN["short_seconds"],hour_max_bytes=FROZEN["max_hour_projection_bytes"],daily_max_bytes=FROZEN["max_total_evidence_bytes_24h"])
if __name__=="__main__":
    print(json.dumps(assess(Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()),indent=2))
