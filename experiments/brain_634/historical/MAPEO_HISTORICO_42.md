# Brain 6.3.4 — mapeo histórico de 42 pruebas
2026-12-30. PAPER ONLY, sin red en las pruebas, sin entradas, sin modificación de repositorio, workflows, ledger ni PAPER2. Se han ejecutado exclusivamente las suites offline sobre copias extraídas a directorios temporales independientes.

## Fuentes exactas y resultados propios

* Collector_Shadow_v0.1.2rc1_Chap.zip: SHA-256 `7e17839ce171c9466ea115828b4158c6307d4226663bbddee3c6fbbfe48fc35e`, 62.975 bytes. Coincide con auditoría Muse 15/12, incluida. Tests originales: 37/42 (17/20 propia, 11/13 Muse V011, 9/9 Muse V012).
* Collector_Shadow_v0.1.2rc2_CHAP.zip: SHA-256 `b8b1bd8af90b7f7eeebf16c68bd164974148e9bf93c3497917367ec0ddb5d444`, 101.415 bytes. Validación de ORIGINALS.sha256 y contrato previo: OK. Originales: 35/42 (13/16 propia de colector, 4/4 política, 18/22 Muse; 2 subtests fallidos en un caso cuentan como un test). Contrato revisado **propuesto**, no aprobado por Muse/Iban: 42/42 (16+4+22). RPC adicional 7/7. Los originales se conservaron; se compararon los textos de los tests y los cambios revisados afectan fixtures (incluido proveedor PumpDev en el caso baseline, y pubkey CURVE), no aserciones. No se convierte la propuesta en aprobación.
* ZIP final 6.3.3: SHA-256 `2e86338c3fa51b3b840a3140f761e603f76395eb1ed6c51f551df7155e812758`, extraído de Library. Collector tests 22/22 con fixture de captura 6.3.2 SHA-256 `868f704c77705409a7a959c8f1cc0ef009da1c291d4932c817a6039da9b9f6bc`. No incluye equivalentes completos de los 42 casos de la arquitectura anterior.
* Entorno de la reproducción: Python 3.12.16, websockets 16.0 ya instalado. El pin histórico es websockets>=12,<16, por tanto la reproducción histórica usa una dependencia fuera del contrato declarado; los tests de red usan dobles falsos y las cifras coinciden con la auditoría histórica, pero no se afirma reproducción de entorno idéntica. No se instaló software de pago ni se usó red de mercado.

## Matriz
historical_mapping.csv contiene exactamente los 42 IDs originales con resultados de rc1, rc2 original y rc2 contrato propuesto; mapeo conceptual con pruebas/funciones exactas de 6.3.3, grado de cobertura y límite de cada fila.
* 42/42 identificados y mapeados; 18 relaciones parciales, 24 sin equivalencia funcional.
* 0/42 acreditados como equivalentes completos en 6.3.4 por esta actividad, **no** significa 42 pruebas ejecutadas y falladas en 6.3.4. No se trasladan los verdes de un diseño a otro y no se cambia el criterio de aceptación.
* El cambio de arquitectura (Solana/PumpPortal vs PumpPortal/PumpDev, observación en sombra sin gestión P0-P3) deja capacidades antiguas de cohorte, enriquecimiento y política sin equivalente. No deben relajarse ni declararse dispensadas sin aprobación escrita.
* La prueba de 1h/24h sigue independiente y bloqueada por gate/auditoría; 42/42 de contrato revisado sobre rc2 no autoriza continuidad del producto nuevo, ni entradas.

## Reproducir
Extraer cada ZIP histórico en carpeta independiente.
rc1: python3 -m unittest discover -s tests -v; python3 -m unittest -v test_aceptacion_v011_claude_v2 test_aceptacion_v012_claude.
rc2: python3 -m unittest discover -s tests -p test_collector_shadow.py -v; python3 -m unittest discover -s tests -p test_shadow_policy.py -v; python3 -m unittest -v test_aceptacion_v011_claude_v2 test_aceptacion_v012_claude; python3 -m unittest discover -s tests -p test_collector_shadow_rc2_contract.py -v; python3 -m unittest -v test_aceptacion_v011_claude_v2_rc2_contract test_aceptacion_v012_claude_rc2_contract; python3 -m unittest -v test_rpc_rc2.
6.3.3 final: BRAIN632_SAMPLE=/path/live_sample python3 -m unittest -v test_shadow test_muse_observer en experiments/brain_633.
Las salidas reales completas y códigos de retorno se adjuntan. make_mapping.py reconstruye la matriz a partir de las salidas. No ejecutar run: solo tests offline.
