# PAPER2 #298 radar 4+3+1 — frozen shadow protocol
PAPER ONLY. Experimental branch only. No main, ledger, trading or FOMO API writes.

The selector in brain_clean_v1.py at 71125e43dfa725e42620e9e898a0dac50ac56ff0 is unchanged.
Source: run 50516423268, artifact 17320704531, SHA-256 ccf4b080e8b81b9c9e34ee5b9a16daaaeded54d0e1137954a093387507a88961.

Three branch push runs (stages 1/2/3), each seven live public DexScreener polls at a target start interval of 30 seconds; each stage restores the exact source ZIP and, after stage 1, the preceding shadow report from its exact push SHA and checks its ZIP digest. Stage 3 publishes the cumulative 21-poll report. Actual start/end times and inter-poll gaps remain visible. Missing or timed-out quotes are not counted as received, and selection vs attempted requests vs receipt are distinguished. A positive price on a different pool does not count as a quote for a watched/held pool. Frozen rotation advances on selection, not quote receipt. The protected hash covers every source state field except the two shadow cursors and allocation journal; the source archive remains unchanged.

Acceptance: 20+ observations, 3+ run IDs, correct allocation and cursor on every poll, no active omitted, radar exact-positive quotes in a majority of polls, source reconciliation and intact protected digest. Additional fail-closed check: all selected requests actually attempted. Stage 3 fails if any criterion fails; artifacts are uploaded on failure too. Audit is conditional on successful evidence, not CI green. The real baseline has no active positions; three-active priority is covered offline only.

Population eligibility is frozen at the #298 report timestamp so the audited queue does not change mid-experiment. This is intentionally a rotation experiment, not evidence that the frozen watchlist contains new coins or that the system can discover them at birth. Each selected pool has a snapshot reason and estimated age; live returned pools carry current age, gate, and price. Unknown age/quote is not classified as fresh. Results are indicative quotes, never fills, exits or executable valuations. No discovery, trade gates, financial history or engine state is changed.

Offline regressions (using exact #298 archive): 21-poll rotation and 71/71 coverage; three-active priority; correct-pool positive-price requirement; missing quotes and cursor progress; three distinct runs and majority criterion with mocked network. Run: SHADOW_SOURCE_ZIP=PAPER2-298.zip python -m unittest -v test_radar_431_shadow.py.
