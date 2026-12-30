"""Diagnostic only: no mounts, paid services, network or live authorization."""
import json, os, sys
from pathlib import Path
from joint_638 import freeze
def assess(path):
    f=freeze(); p=Path(path).resolve(); s=os.statvfs(p)
    return {"path":str(p),"filesystem_available_bytes":s.f_bavail*s.f_frsize,
            "filesystem_total_bytes":s.f_blocks*s.f_frsize,"filesystem_block_bytes":s.f_frsize,
            "hour_byte_ceiling":f["storage"]["hour_bytes"],"daily_byte_ceiling":f["storage"]["day_bytes"],
            "kernel_hard_quota_verified":False,"required":"dedicated non-shared quota or capped filesystem, measured with independent ENOSPC/EDQUOT proof, all session paths/temp/SQLite included; per-section caps with no borrowing; no deletion to pass",
            "host_cost_zero_verified":False,"live_authorized":False,"gate_pass":False}
if __name__=="__main__":print(json.dumps(assess(sys.argv[1] if len(sys.argv)>1 else "."),indent=2))
