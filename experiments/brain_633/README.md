# Brain 6.3.3 — laboratorio aislado, PAPER ONLY, sin entradas
30/12/2026. Base: auditoría Muse 6.3.2 y ZIP exacto SHA-256
`868f704c77705409a7a959c8f1cc0ef009da1c291d4932c817a6039da9b9f6bc`.
La rama parte de main pero no integra ni modifica sus motores, workflows ni ledger.
Decoder y suscripciones de 6.3.2 preservados; nueva captura mediante `shadow.py`.

## Ejecutar (Python 3.11+)
Desde el directorio de este laboratorio:
```sh
python -m pip install -r requirements.txt
python -m unittest -v test_shadow
python shadow.py --replay /ruta/6.3.2/evidence/live_sample --out replay_nuevo
python shadow.py --seconds 60 --out captura_nueva
python probe.py MINT_PUBLICO --hypothetical-lamports 1000000 --out probe_nuevo.json
```
Con la muestra exacta disponible, exportar BRAIN632_SAMPLE con su ruta absoluta antes
de unittest para ejecutar también el replay. No incluir datos crudos de 11 MB en Git.
La prueba live usa dos suscripciones públicas de solo lectura y un plazo global.
El probe hace tres lecturas RPC acotadas (detiene ese lote ante 429) y dos cálculos
GET de Raydium sin wallet; tamaño en lamports meramente hipotético, no EUR ni saldo.

## Diseño
- Un reloj de recepción común anclado a monotonic en live; ventanas por ACK y
  última evidencia de transporte, intersección explícita y huecos censurados.
- Reconciliación por mint + firma, no por símbolo; conserva las dos horas.
  No confunde finalized tardío con fallo de detección. El denominador de
  completitud independiente sigue sin existir; la fracción es transporte, no cobertura real.
- Dedup temprano por hash del contenido de notificación en LRU acotada; identidad
  de eventos persistente en SQLite por sesión, incluido a través de reconexión.
  Evicciones del LRU contadas; duplicados antiguos todavía rechazados al decodificar.
- Cola de aplicación de 256 por fuente, contrapresión acotada de hasta 1 s, pico, demora, desbordamiento y pendientes
  no procesados registrados. Backoff acotado y reconexión; no se reconstruye el hueco.
  El retraso evento→recepción no mide ejecución ni buffers internos del proveedor.
- Diario compacto encadenado por SHA-256, segmentos 4 MiB sin borrado automático,
  límite total configurable (512 MiB por defecto; 4–8192 MiB), límite SQLite de páginas.
  Cada sesión es un directorio nuevo. Un tope detiene la sesión, no equivale a continuidad.
  El diario es de eventos filtrados, no un registro íntegro de frames.
- Salidas: exactitud de mint/tamaño/ruta/umbral, costes y frescura obligatorios;
  stop indicativo pendiente aunque falte liquidez, nunca cierre inventado.
  Las cotizaciones de proveedor no prueban liquidez ejecutable; coste real desconocido
  => neto desconocido. No se conectan órdenes, wallet, ledger ni capital.
  Probe independiente, no loop de stops ni gestión de posiciones.
- Seguridad: 429 y transacciones no soportadas, desconocidos. Largest accounts no
  equivale a holders únicos; no se autorizan entradas incluso si el diagnóstico pasa.

## Puertas de aceptación (no superadas por una muestra)
1. 24 h en host autorizado gratuito con evidencia de ≥95% cobertura temporal
   y hueco ≤5 minutos; distinguir transporte de cobertura de mercado.
2. Denominador independiente de nacimientos (≥95% objetivo), reconciliación con
   tolerancia finalized definida antes de prueba. Medir edades y faltantes.
3. Medir consumo real y prueba de carga, recuperación y estabilidad; calibrar límite de disco
   antes de prueba larga; reinicio de proceso no recupera historia perdida.
4. Holders/autoridades observados y rutas de salida exactas con costes y liquidez
   comprobables; stop sometido a prueba de caída y hueco con cotización independiente.
5. Mapear 42 criterios congelados de Collector Shadow; no sustituirlos por esta suite.
6. Autorización explícita de Iban en otro momento; esta versión nunca habilita entradas.

## Revisión Muse 30/12/2026 — puerta congelada 1h/24h

Prevalece `muse_thresholds_v2.json`, publicado **antes de las pruebas**, sobre
los valores previos de transporte. Uptime individual ≥99%, 0 huecos sin causa,
0 duplicados, discordancias explicadas al 100%, proyección ≤512 MiB/24h;
la cobertura independiente sigue sin acreditarse. Una desconexión por ausencia
de frames se registra como hueco; un pong no acredita captura. Los intervalos
del replay antiguo son aproximaciones de transporte, no uptime validado.
Los percentiles por fuente faltantes se indican como null; no hay umbral de latencia.
No se considera aprobada una ventana que no sea live y completa.

```sh
python -m unittest -v test_shadow test_muse_gate test_exit_replay
python muse_gate.py /ruta/sesion --phase 1
python shadow.py --seconds 86400 --prior-short /ruta/sesion_1h --out sesion_24h
```

El auditor bloquea 24h hasta aprobar cada criterio. Por diseño actual la cobertura
independiente y el mapeo de los 42 criterios anteriores no pueden aprobarse
sin una implementación adicional y evidencias. No hay proveedor independiente
gratuito validado, ni prueba real de 1h en este entorno. El análisis en sombra
de salidas `exit_replay.py` requiere el ZIP privado exacto PAPER2 #422;
no lo guarda ni altera en el repositorio. Solo diagnóstico, nunca ejecución.

```sh
BRAIN632_SAMPLE=/ruta/6.3.2/evidence/live_sample BRAIN422_ARCHIVE=/ruta/PAPER2-422.zip python -m unittest -v test_shadow test_muse_gate test_exit_replay
python exit_replay.py /ruta/PAPER2-422.zip --out /ruta/replay_422.json
```
