# Brain 6.3.3 — final Muse protocol (isolated)
PAPER ONLY, zero capital, no entries, no FOMO API, no orders, no wallets.
New experimental branch based on the earlier frozen branch. The JSON `muse_denominator_freeze.json` supersedes incompatible earlier thresholds. It was committed before tests at 89dfda20af62de5c5b84df25c0232feac0fe50c3.

## Reproduce
From experiments/brain_633 with Python 3.11+ and websockets==16.0:
- `BRAIN632_SAMPLE=/path/live_sample python -m unittest -v test_shadow`
- `python -m unittest -v test_muse_observer`
- `python muse_observer.py --replay /path/live_sample --archive-rpc /path/rpc_sample_crosscheck.json --out new_replay`
- `python muse_observer.py --seconds 25 --preflight --out new_preflight` (real readonly probe, not the one-hour acceptance run)
- `python muse_observer.py --seconds 3600 --out new_1h` (requires reliable runtime; requires no measured local backlog loss)
- 24-hour execution intentionally disabled until the one-hour gate is independently audited.

Collector stores births and per-mint minute/quote aggregates; optional unique user count not stored. Compressed rolling journal and raw sample windows carry SHA-256 chain and manifests. Signature repetition measured separately from identical notification duplicates. Censored gaps include no-frame timeouts; the conservative transport uptime undercounts quiet sources rather than asserting data coverage. Source event times matched only when available. Trade sample historical denominator uses strict interior finalized slots, observed signature anchors, method-independent not provider-independent RPC; absent exact boundaries, errors, 429 and quota limits censor. Live RPC birth lookup checks exact mint; version 1 unsupported is censored. Holder counts remain unknown; previous probe remains separate and cannot authorize entries. All-market birth recall not measured (union excludes births missed by both). Bounded local application queues measure peak, lag, backpressure and discarded pending frames; upstream queues and resource-limit stress/recovery still need an operational audit. Short preflight cannot establish storage projection, continuity or coverage.

## Exit protection
Independent `exit_lab/` module: run its regression suite and read-only replays from exact archived #419 and #422. No historical execution is inferred. See frozen exit criteria there. No ledger is written. No integration with any production path.

## Gates
99% uptime each, zero unexplained gap, all observed discordances individually resolved, random predeclared concordant sample validated, zero duplicates in final diary, per-source latency stats, 3×60s samples in 1h and 12 in 24h (fixed offsets), 64 MiB/1h and 1 GiB/24h including evidence, projection from 1h. Require all; a censored trade denominator is not a pass. No 42-item legacy equivalence or operational 7/10 claimed.
