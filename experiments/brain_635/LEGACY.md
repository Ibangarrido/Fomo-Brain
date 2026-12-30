# Original 42 — unchanged criterion
Re-ran exact historical rc1 and rc2 source ZIPs archived in 6.3.4. rc1 37/42; rc2 35/42. Verified rc2 ORIGINALS.sha256 and byte equality of each executed original file with frozen_originals. Python 3.12.16 / websockets 16.0 installed (historical pin <16; not an identical dependency environment).
No revisions to the official test suite, no retroactive credit. The previous rc2 revised-fixture contract is not approved.
 
Seven distinct rc2 failing original IDs:
1. test_create_event_sets_sol_baseline_before_dexscreener: no initial SOL price.
2. test_pumpdev_raw_units_normalised: raw units no longer establish SOL baseline without verified denomination.
3. test_bonding_curve_decode_and_tracker: no observed curve under original fixture.
4. test_06_curva_y_dexscreener_mismo_ciclo: no RPC curve source produced.
5. test_08_dos_fuentes_una_baseline_con_procedencia_real: expected baseline absent.
6. test_06_curva_con_decimales_de_la_cotizacion: two failing subtests (6 and 8 decimals, counted as one).
7. test_02_pool_invalido_heredado_no_tumba_el_lote: valid-mint observation absent.
First five also fail rc1. The source contract involves PumpDev, SOL baselines, curve pricing, enrichment and priorities. Do not inject a guessed SOL denomination, bypass pubkey validation, or simulate enrichment success. Need valid source provenance and proper curve quote units on the current design; remaining legacy capabilities need explicit implementations and original contract adapter. No 42/42 achieved.

The new suite advances conceptual coverage in dedup, transport gap lifecycle, preservation of committed identities, unknown observations after restart and no liquidity-minimum hold; it does not execute the old interfaces or establish full equivalence. Prior 42-row mapping is retained verbatim in brain_634/historical/historical_mapping.csv. New historical replay exercises real previously captured frames but not the old policy/curve fixtures. 0/42 fully accredited for 6.3.5. Gate passes false irrespective of laboratory counts.
