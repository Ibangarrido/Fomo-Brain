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

## Extensión Muse congelada (rama experimental/brain-6.3.3-muse-frozen)
El commit d6124076e74083c8f8f5b7b20cada9e7fe682b37 fija los umbrales
antes del replay y de las nuevas pruebas. Son decisiones de Chap propuestas para
Muse; no equivalen a su aprobación. El CLI rechaza cualquier captura de más de
3600 segundos hasta que la puerta independiente esté acreditada.
```sh
python shadow.py --replay /ruta/6.3.2/evidence/live_sample --out replay_nuevo
python muse_audit.py replay_nuevo --out replay_audit.json
python exit_replay.py /ruta/PAPER2-422.zip --out exit_replay.json
BRAIN632_SAMPLE=/ruta/6.3.2/evidence/live_sample BRAIN422_ZIP=/ruta/PAPER2-422.zip python -m unittest -v test_shadow test_muse
```
El auditor comprueba toda la cadena y el tamaño declarado, calcula latencias
P50/P95/P99 por fuente (sin timestamp se censura), discordancias explicadas
sin atribuir causas inventadas y proyección conservadora de disco por tiempo
común. Sin enumeración independiente de nacimientos no existe cobertura
demostrada; no se implementa una estimación a partir de la unión de las fuentes.
Replay de #422 usa únicamente observaciones archivadas dentro de cada posición,
no interpola huecos ni convierte precio indicativo a ejecución. No modifica
el ZIP. El guard conserva el stop indicativo al faltar liquidez incluso a cero.
Transacción de versión no soportada: una consulta acotada, después censura.
La batería anterior 42/42 no está disponible en este paquete; no sustituir por
los nuevos tests. Las pruebas nuevas de esta rama son locales, no CI.
