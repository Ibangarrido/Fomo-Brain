# Brain 6.3.7 — laboratorio integrado PAPER ONLY

Sin entradas, sin dinero, sin FOMO, sin Oracle, sin servicios de pago. No iniciar
Codespaces, captura de mercado ni peticiones EUR hasta aprobación y coste cero.
No existe interruptor live en joint.py. El adaptador HTTP EUR está bloqueado por la
congelación: solo fixture en esta iteración.

- `muse_637_freeze.json` complementa, no reemplaza, los dos freezes de 6.3.6.
- Un directorio por sesión, 17.000.000 bytes observer, 3.000.000 salidas,
  1.500.000 EUR y 869.621 metadatos = 22.369.621 bytes. Se cuentan archivos
  recursivos, incluyendo temporales/journals, sin transferir presupuesto.
  Verificación en puntos de control, no cuota física de sistema de archivos;
  los límites internos heredados y la reserva final no garantizan picos de
  escritura bajo cargas reales. Sesión incompleta o excedida falla cerrado.
- Reutiliza Observer y la cohorte congelada de 30, respetando sus cuatro fallos.
  Es una integración de fixtures sucesivos bajo el mismo presupuesto, no
  monitorización concurrente de mercado ni hora validada. Proyección x24
  aritmética para fixture, no certificación de tamaño real.
- Fuente propuesta: Kraken spot public Trades SOLEUR, datos públicos sin clave
  según documentación: https://docs.kraken.com/exchange/guides/general/historical-data
  y https://docs.kraken.com/exchange/guides/rest/api-keys. Selección de la última
  transacción no posterior al recibo de salida, antigüedad máxima 120 s. Conserva
  respuesta íntegra base64/hash, identidad del recibo, fecha y precio decimal.
  No es oferta ejecutable SOL/EUR; bruto/mínimo son indicativos (fixture).
  El coste de red, neto y realizado siguen desconocidos. Sin reintentos ni
  sustitución de fallos. Par exacto SOLEUR pendiente de contraste live.
- Verifica la evidencia EUR y los estados de stop con apertura SQLite de solo
  lectura. Las filas de la cohorte describen el momento de cada intento; una
  recuperación posterior puede marcar más gaps. Nunca se borra un gap.
- `legacy_637.py` traza los 42 IDs exactos a evidencia actual parcial y límites;
  jamás cuenta esas pruebas como las originales acreditadas. Siete fallos de
  rc2 histórico quedan priorizados; no relajar sus contratos ni añadir módulos
  de entradas sin aprobación.

## Reproducción offline desde esta carpeta
```sh
python -m unittest -v test_637
python joint.py /tmp/new-637-session
```
El destino debe no existir. La prueba de una hora real y las 27/30 rutas reales
siguen bloqueadas; no se autoriza ninguna promoción. Nota operativa 5/10.
