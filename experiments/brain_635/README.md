# Brain 6.3.5 — experimental PAPER ONLY

Parent: experimental/brain-6.3.4-muse-20261230 at e2fb001a24ee59f68310bc07593823db89e7ffad.
The frozen.json bytes are unchanged (SHA-256 d084373677b6e6cfd5486c35b5536946e49b3c1c922590d9faddbbffe0751f95).
No entry/transaction/order API, real position, wallet, FOMO API, PAPER2, ledger or workflow changes.
0 EUR; no deployment. The 24h path remains disabled.

## What changed
- observer.py is an experimental derivative of the 6.3.3 observer; frame ingestion now calls DurableArchive directly only in the three prescribed 60s sample windows. Every receipt and parsed JSON body is retained exactly (not original wire whitespace). Chunk manifests use SHA-256 chain, fsync and atomic replacement. Restart cannot promote an incomplete interval.
- Signature identity moved from an unbounded Python set to a bounded SQLite table of SHA-256 keys. Sample slot dictionaries and birth metadata remain limited by session length, not a fully bounded memory design. Duplicate notifications remain measurable before event dedup.
- Common-window reconciliation selects all observed discordances and the frozen concordant sample according to receipts strictly inside common transport. Neither source proves total market coverage. RPC 429 is censored, not converted to zero. No provider rotation or order endpoint.
- StopStore retains the first frozen -15% indicative stop and gap flag via SQLite FULL synchronous transaction, before returning result. On reopen it sets unknown monitoring interval for existing fixture rows. A failed/uncommitted observation is not claimed to have survived. No market position is created or monitored by this store. Quotes, actual execution and protection are still unproven.
- The budget ceiling is the frozen hour maximum 22,369,621 bytes (24x <= 512 MiB). Conservative component allocations (raw 30%, journal 15%, SQLite pages 12%, RPC 10%) leave room for rollback journals, manifests and metadata; final file sizes are measured including summary. This is intentionally conservative and may censor a session early. It is not a measured live storage guarantee. No automatic 24h continuation.
- The frozen gate is evaluated with legacy_passed=0 and always returns gate_pass=false pending independent audit. A summary is meaningful only if sample manifest and journal are intact and no failure marker exists.

## Reproduce (offline)
From experiments/brain_635, Python 3.12.16; existing websockets 16.0.
`python -m unittest -v test_635`
Parent tests: `cd ../brain_634; python -m unittest -v test_compact`; `cd exit_lab; REPLAY_422_ZIP=/absolute/PAPER2-422.zip python -m unittest -v test_exit_634`.
Replay previous archived frames (relative window placement synthetic):
`python replay_samples.py /absolute/CHAP_MUSE_6_3_2/evidence/live_sample /new/replay-dir`
Legacy exact suites and failures: LEGACY.md. No legacy assertions or fixtures were changed.

## Future authorized session only
A host decision, quota/cost checks and disk/network preflight are prerequisites. With the operator present and authorization confirmed, use a fresh output directory:
`python observer.py --seconds 3600 --out /new/capture-dir --authorized-host`
The flag is an operator attestation, not automatic host validation. Do not use current temporary development environment for continuity certification. If interrupted, preserve the directory, inspect committed archive prefix and censor session; start a fresh measurement rather than combining fragments. Independent Muse audit before any further phase. No entries.
