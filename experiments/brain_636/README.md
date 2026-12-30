# Brain 6.3.6 — PAPER ONLY, 0 €, 0 entradas
Parent 6.3.5 af1a9cf130bf66bb9905635260752277a661ab9e. Frozen exact sha256 d084373677b6e6cfd5486c35b5536946e49b3c1c922590d9faddbbffe0751f95. No main/PAPER2/ledger/workflow modifications. No wallet, order, transactions, FOMO API or paid infrastructure.

## StopStore + position + quote
- `PaperExit` extends the existing SQLite StopStore; explicitly seeds **pre-existing invented inventory** only in isolated files. This is not a strategy entry. Position binds immutable synthetic ID, actual-format mint, integer raw size, simulated EUR/raw-unit baseline and time. The frozen -15% threshold and 120 s freshness remain in parent StopMonitor. Mark is still a synthetic EUR observation, not an actual EUR market feed.
- Persist stop first; even if liquidity=0, stop does not get blocked by entry minima. Quote only after pending stop; quote receipt plus exact raw body and SHA commit atomically. A kill after stop but before receipt preserves pending stop and on reopen latches gap; absent receipts are not invented. All receipts can be recomputed structurally using stored bytes and binding.
- Fixed GET-only Raydium compute endpoint (not transaction endpoint), no redirects; exact input mint/amount, output WSOL, 200 bps quote setting inherited from 6.3.3, min output, sequential route and fees with valid base58 keys, bounded response, local receipt age, HTTP errors rejected. An injected transport always reports FIXTURE_QUOTE_STRUCTURAL. A direct HTTPS response would be labelled PROVIDER_QUOTE_RECEIPT_VERIFIED if shape and receipt age match; that says nothing about market-data age, independently verified pool state, execution or net EUR. Fees are provider-reported per mint, network fee unknown. No fake simulated closure, EUR conversion, execution or protection. Direct HTTPS has NOT been executed.
- Separate stop database, standalone allocated max 2,236,962 bytes (10% of frozen hourly total), SQLite page ceiling leaves space for rollback journal and overhead. Disk failure rolls back; previous intent remains. Not combined with full-size observer; integration of both in a single hard-capped live session is still pending. No claim that hourly/day storage was measured or that physical power failure is equivalent to SIGKILL.
- Lab does not monitor a real holding, and does not change the prior collector's gate. Observer in 6.3.5 still uses legacy=0, no 24h activation.

## Reproduce (offline)
From experiments/brain_636:
`python -m unittest -v test_636`
`python demo.py /new/empty/dir` (parent directory must exist; fixture only)
`python legacy_audit.py /absolute/Collector_Shadow_v0.1.2rc2_CHAP.zip ../brain_634/historical/historical_mapping.csv /new/legacy.json`
`python host_preflight.py` (diagnostic only)
Regression: parent README instructions, test_635 (20), test_compact (8), test_exit_634 (21; exact PAPER2-422 input only). Existing Python 3.12.16 and websockets 16.0 (historical requirement <16; not exact dependency reproduction).
Legacy runner checks archive hash, originals file SHA and equality with executed files, uses all 42 exact IDs, disallows socket connections, labels historic results explicitly. rc1 37/42, rc2 original 35/42, current architecture fully accredited 0/42. No assertion or frozen config changed. No credit transferred. See prior LEGACY.md and per-case JSON in evidence. No 42/42 achieved.

## Host / costs
No authorized host or account quota attestation at this cut; preflight diagnostic does not launch a machine. See INFRAESTRUCTURA.md. No live hour, market quote, storage/live gate or 24h certification. Still 5/10 operational pending Muse independent audit.
