# CHAP/MUSE — Crypto.com Exchange public data shadow adapter
30/12/2026 | PAPER ONLY | 0 EUR | 0 entries | no private credentials, no API FOMO, no Codespaces or live market requests.

## Documentary verification
- Official [Exchange v1 market data REST](https://exchange-developer.crypto.com/exchange/v1/docs/api/rest-single-page/): unauthenticated instrument catalogue, ticker (last/bid/ask, 24h volume, volume value, open interest), trade history, book snapshot, candles and valuations.
- Official [WebSocket v1](https://exchange-developer.crypto.com/exchange/v1/docs/api/websocket-single-page/) and [common reference](https://exchange-developer.crypto.com/exchange/v1/docs/api/websocket-common-api-reference): dedicated market endpoint, public subscription and heartbeat handling. Public ticker, trade, candlestick and book channels exist. Institutional reference contains examples: https://exchange-docs.crypto.com/exchange/v1/rest-ws/index-insto-8556ea5c-4dbb-44d4-beb0-20a4d31f63a7.html
- Official [OTC pairs](https://help.crypto.com/en/articles/10660416-crypto-com-exchange-otc-trading-pairs) documents SOL/EUR and BTC/EUR **for OTC only**. This is not evidence that SOL_EUR is available in the public spot catalogue or has usable trades/liquidity. Status: UNVERIFIED. SOL_EUR and BTC_USD are candidate symbols, not verified listings. BTCUSD-PERP appears in official documentation; current active listing and market access are not verified. CCY_PAIR expected for spot (secondary implementation reference: https://www.monte.trade/venues/market-data/cdc); any actual schema change fails closed.
- The API documents dated futures and perpetual swaps; this adapter limits derivatives to BTCUSD-PERP and parses funding/mark values via REST. It does not claim regional eligibility to trade derivatives, nor implement long/short, orders or leverage.
- Public data feed shows trades but does not identify beneficial owners or Solana wallet addresses. It cannot replace PumpPortal/Solana for new mints.

## Integration decision
Add a standalone pure Python adapter in a new branch from audited 6.3.8, commit ce7fe0553709836436fd5f0bf8dba9bb8a3a5281. No transport exists; request_plan and ws_plan describe requests without executing them. Catalogue, REST and WS parsing operate on supplied bytes. Test fixtures never count as live data, verified execution, real routes or profitability. No changes to observer/scheduler, PaperExit, frozen files or accounting. Kraken SOLEUR remains the frozen primary source in 6.3.7/6.3.8; Crypto.com EUR is a separate shadow comparison candidate, not an automatic fallback. A source change needs Muse/Iban approval and a new freeze before prospective testing.

| Feature | Offline implementation | Remaining |
|---|---|---|
| Instrument validation | exact base/quote/type/status and unique symbol | live catalogue and active listing |
| SOL/EUR comparison | trade <= target, 120s bounded receipt/age, exact pair, no future-only, duplicate conflict or ambiguity; SHA-256 | verify public spot availability; HTTP status, content-type, redirects, receipt/body retention, cross-source comparison |
| Bitcoin | spot and perpetual ticker/trade/candles | active catalogue, timing, actual volume and availability |
| Derivatives | catalogued perpetual only; funding/mark REST contracts; OI field | dated futures, expiry, live funding and fees |
| Book | REST snapshot; rejects crossed levels; source timestamp unavailable so never fresh | WS snapshot/delta sequence recovery, timestamp, depth |
| WebSocket | inert subscription/heartbeat, normalizes trade/ticker/candlestick frames | real socket lifecycle, heartbeat timeout, reconnect/gaps, subscribe ACK, sequence/dedup pipeline |
| Storage | bounded single fixture payload | joint session quota and independent OS hard-quota proof before live |

Volume fields preserve documented distinctions: v=reported quantity volume; vv=reported USD-valued 24h volume, not EUR; oi=open interest, not trading volume. Derivative units require instrument-specific contract metadata before notional calculation; no conversions implied. Candle time is interval start, not execution time. Candidate EUR uses millisecond timestamp conservatively and rejects conflicting latest prices; nanosecond sequencing not implemented. Quote receipts only hash the input, do not persist it; fixture generator provides reproducibility. No network imports or live switch. No live queries executed (including catalogue).

## Reproduce
From repo root:
```sh
cd experiments/crypto_com_shadow
python -m unittest -v test_adapter
```
Standard library only. Tests block socket construction; synthetic catalogue/trade messages do not substantiate live listings. See test-results.txt for actual run. This suite is additional, not original 42 nor a rerun of 117 inherited regressions.

## Next gate, without changing frozen criteria
1. Iban authorizes venue and specific public read-only requests; independent zero-cost and OS quota evidence.
2. Freeze prospective plan and joint budget with observer/exits/EUR; keep 512 MiB/24 h and original denominator. Implement bounded transport with no credentials, no redirects, no retry/fallback for EUR; capture raw bytes, request/receive timestamp and hash.
3. Check catalogue identity, verify live SOL_EUR trade timestamp/latency, test public BTC feeds and continuity, run shadow comparison without executing trades. No credit for missing, stale or censored observations. WebSocket book sequencing and gap coverage need dedicated tests.
4. Only then consider integrating with the existing prospective 30-route cohort (>=27 real routes). This adapter supplies no routes or stops and cannot raise the operational score. Original 42 remain 0 accredited, live routes 0/30, live gate closed. No net/realized gain.
