# CHAP/MUSE Brain 6.3.8 — PAPER ONLY

Base 6.3.7 `d2fdd58fdb0e9c5d286ef22126921fd9e1d70a66`.
Freeze 6.3.8 committed before tests (`1f0bb180da420cd3feb35b690d50f2d0982e3555`).
Parent frozen files unchanged. No entries, €0, no FOMO API, Oracle, paid services,
Codespaces, market HTTP, live hour or promotion.

## Offline concurrency

`joint_638.py` starts the inherited 30-case cohort in a separate spawned process
and the inherited Observer in the parent. The first persisted stop signals the
parent, which records an observation in the hash-chained journal before the exit
worker resumes. Subsequent synthetic frames are submitted while the worker is
active; scheduling determines their count (up to 100), so repeat runs can differ.
The deliberate barrier demonstrates overlap and isolation, **not** unrestricted
real market load or actual simultaneous CPU processing. EUR replay follows the
cohort, not concurrent live EUR requests. The inherited four censored outcomes
are not replaced. No actual market routes, prices, cost or execution verified.
Audit checks receipt accounting, observer journal and fixture overlap timestamps;
the outer SHA256SUMS protects the packaged evidence against changes.

## Storage

Independent inherited caps: 17,000,000 observer; 3,000,000 exits;
1,500,000 EUR; 869,621 metadata. Total 22,369,621 bytes/h, 536,870,904
for 24 full hourly allocations, within 512 MiB/24 h (536,870,912).
Monitor samples 5 ms (plus scan time) with logical and allocated blocks
(st_blocks*512), including visible directories, journals and temp files. Each
sample rejects unsafe paths, unknown sections and breaches, without borrowing.
Race counts report disappearing paths; root overhead is checked separately.
Sampling can miss write spikes and filesystem metadata not attributed to files,
and the monitor does not synchronously intercept every write. It must not be
called a kernel quota. Final scan includes the final report. No files are removed
to pass. A failure leaves a censored marker or the original OPEN marker.

Physical enforcement remains BLOCKED: no dedicated, audited hard quota is
available on this shared test filesystem. A future host must provide independently
verified capped storage or filesystem quota, with all session files, temp paths,
SQLite journals and reservation overhead accounted for. Before any live test,
prove a bounded write rejects with ENOSPC/EDQUOT on a disposable directory on the
authorized host; retain evidence, confirm isolated paths and independent
subcaps. Never fill a shared disk or create a mount/Codespace here. Manual host and
zero-cost evidence are mandatory; preflight never enables live.

## 42 originals

Historical rc2 bytes and exact 42 IDs unchanged; rerun via inherited legacy_audit.
35/42 reproduced in rc2, not accreditation of 6.3.8. The 16 partial references
from 6.3.7 are preserved, with new partial evidence on IDs 4,12,15,31,38. The
new helpers calculate explicitly identified quote/raw units and decode the old
binary fixture (not real account validation); no inferred SOL, no PumpDev
adapter, no RPC curve tracker, no complete enrichment cycle or invalid pool
batch isolation. They do not replace original acceptance tests or enter the
live path. IDs 21 and 42 remain untouched by the new module. Current original
equivalence remains 0/42. No waivers.

## SOLEUR

`eur_plan.py` prepares a read-only prospective protocol based on the unchanged
6.3.7 exact endpoint and 120 s criteria. Replay covers inclusive 120 s,
rejection at 121 s and inherited errors (429, malformed, missing, stale, future,
wrong pair and invalid number). Real pair, rate limits and latency unverified.
No HTTP can be called by this harness. No fallback or retries. Gross/minimum
indicative only, net and realized null.

## Reproduce from the evidence ZIP

See INFORME_CHAP_MUSE.md and SHA256SUMS. From this directory:
```sh
python -m unittest -v test_638
python joint_638.py /path/to/nonexistent-session
python preflight.py .
python eur_plan.py
```

All lab tests and historical execution are offline. Real gate remains blocked:
one prospective hour, 27/30 real routes minimum, no entries, no promotion.
Operational rating remains 5/10.
