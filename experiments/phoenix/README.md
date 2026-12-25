# FOMO Brain 2.0 — PHOENIX v0.1
**25-12-2026 · PAPER ONLY · fase 0: observar, no operar · marcador inicial 0/10.**

## Decisión radical

No parchea ni reemplaza PAPER2. Es un colector autónomo mínimo, sin estrategias, capital, órdenes, wallets, API FOMO, ni dependencias de GitHub Actions. El sistema anterior se conserva como referencia. El objetivo actual es demostrar una ventana de 24 horas de observación de nacimientos con evidencia auditable. **No se aprobará por pruebas sintéticas.**

### Contrato congelado v0.1 (antes de resultados operativos)

- Dos conexiones salientes WSS: PumpDev y PumpPortal; solo `subscribeNewToken`. Una conexión por proveedor, por proceso, sin credenciales, sin trade subscriptions ni servicios de pago. Si una fuente rechaza el acceso anónimo, se registra el error y no se cambia a una ruta de pago.
- Registro SQLite dedicado, con hora UTC, reloj monotónico, ID de conexión, clase de evento, hash de frame y cadena SHA-256. No se toca el ledger de Brain. Los hashes permiten detectar muchas alteraciones; sin anclaje externo no prueban autenticidad ni descartan truncamiento del final. Generar y conservar el digest de cierre por separado.
- Nacimiento válido = `txType=create`, mint Solana de 32 bytes y firma de 64 bytes en base58. ACK/control no cuenta. Deduplicación estadística por mint/firma, diferencias de firma para el mismo mint bloquean acreditación. No se transforma un mint de cotización desconocido en SOL. Timestamp del proveedor separado de la hora de recepción; los faltantes quedan desconocidos. No se descarga metadata ni se siguen URLs de los tokens.
- Ping/Pong cada ~10 s, timeout de 5 s; solo pong efectivo es evidencia de transporte, no de entrega de eventos. Se cuentan intervalos entre pongs de la misma conexión hasta 25 s, con máximo 2 s de diferencia entre reloj de pared y monotónico. No se une una conexión con la siguiente ni se rellenan los cortes. La cobertura se calcula por separado por fuente e incluye bordes de la ventana.
- Criterio **fase 0**: ventana completa de 86.400 s; cobertura de transporte >=95% por fuente; hueco máximo de transporte <=300 s por fuente; mínimo 20 mints distintos por fuente y máximo silencio de nuevos nacimientos <=300 s por fuente; cadena de evidencias íntegra, sin saltos de reloj detectados ni identidades de creación contradictorias. El criterio de silencio es conservador: no distingue un mercado sin nacimientos de una fuente que no los entrega. Las 24 h deben pasar aunque haya reinicios, cuyos huecos quedan registrados. Todos los datos ausentes e inválidos se contabilizan. Los porcentajes de captura se expresan respecto a la unión observada, nunca al mercado entero.
- Una ventana aprobada acredita solo transporte + actividad de las fuentes durante la prueba. No prueba la tasa de nacimientos del mercado total, detección cotizada en <=3 min, ejecución de ventas, protección o rentabilidad. La comparación entre fuentes no es una verificación on-chain. No se añaden fases ni se modifican umbrales mirando los resultados.

### Ejecutar en Linux/macOS, en una máquina independiente ya autorizada

Python 3.12 y dependencias de `requirements.txt` instaladas (websockets 16.0). Crear un directorio dedicado con espacio suficiente, sin usar archivos de PAPER2. Este comando **no compra, vende ni crea tokens**.

```sh
cd experiments/phoenix
python -m pip install -r requirements.txt
python -m unittest -v
python phoenix.py --db ./data/phoenix.sqlite collect --seconds 86400
python phoenix.py --db ./data/phoenix.sqlite report --hours 24
```

El ejecutable se limita a ensayos de hasta 24 h. Su base de datos no se borra al relanzarlo. Por defecto, el informe parte del primer arranque; para otro intervalo usar `report --start 2026-12-25T12:00:00Z --hours 24` con la hora real congelada antes del ensayo. Si la ventana aún no terminó, el informe no puede aprobarse. La base está fuera de GitHub, no subirla al repositorio público. Un lock local evita dos procesos sobre la misma base, no coordina otras máquinas. SQLite FULL/WAL persiste los eventos; el cierre o corte de energía puede dejar eventos en tránsito no registrados, no se imputan.
 
Si no hay una sede independiente que permanezca encendida y con acceso a ambas fuentes, **no se declara desplegado**. No usar auto-pings para eludir políticas de alojamiento. Render free duerme por inactividad y su disco es efímero; el equipo del taller no queda 24 h encendido; Oracle fue descartado previamente. No seleccionar un nuevo proveedor que pueda facturar sin autorización.

### Evidencia

- `python -m unittest -v`: 20/20 pruebas, transportes y eventos sintéticos, incluyendo una ventana sintética de 24 h y una fuente silenciosa. No es una prueba de mercado.
- Prueba corta de conexión real: se documenta en SMOKE.md. La sede actual de trabajo no se considera alojamiento permanente.
- Los próximos pasos son: auditoría de Muse del contrato y de la evidencia; sede independiente sin coste ni claves de cartera; 24 h reales; después, y solo después, cotizaciones a horizontes de 1–3 minutos y replay con salidas estimadas. **Fase 0 no contiene ningún motor de trading.**

Fuentes técnicas: https://pumpdev.io/data-api ; https://pumpportal.fun/data-api/real-time/ ; https://pumpportal.fun/fees/ ; https://render.com/docs/free
