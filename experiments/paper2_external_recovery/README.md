# PAPER2 — watchdog externo P0 (24-12-2026)

PAPER ONLY · prototipo de laboratorio · no desplegado.

## Diagnóstico contrastado
- PAPER2 #381 (51539005121) terminó el 24/12 a las 08:57 CET. #382 (51540712680) quedó omitido en ambos jobs; el workflow padre Brain Clean #716 venía de workflow_run (no schedule), lo que explica la exclusión por el if del lanzador. No equivale a un fallo del motor ni a vigilancia.
- En la revisión de hoy no hay runs posteriores de los otros workflows tampoco. La causa interna exacta del calendario de GitHub no es verificable desde el repositorio. GitHub documenta que los schedules pueden retrasarse o descartarse (https://docs.github.com/en/actions/how-tos/troubleshoot-workflows).
- Una corrección del if no restablece un cron ausente. El lanzador está activo y la restauración existente se conserva.
- El watchdog es una vía de recuperación externa, no sustituye al colector continuo ni demuestra protección.

## Alcance
Script Python estándar para Linux/macOS, con GitHub CLI ya instalado y autenticado. No solicita, crea ni almacena credenciales. Por defecto es solo lectura.
```sh
cd experiments/paper2_external_recovery
python -m unittest -v
python watchdog.py
```
El umbral de rescate experimental de 30 minutos no es un objetivo de continuidad. Se busca el último job paper2 exitoso y se comprueba su artefacto exacto (metadatos, NO contenido ni saldo), consultando todas las páginas. Cualquier dato faltante o discrepancia bloquea. No cuenta jobs omitidos. No cambia filtros, importes, stop, motor, workflows, main, ledger ni carteras. 

Después de auditoría de Muse, decisión de sede y aprobación de activar el rescate **en PAPER**, un operador puede solicitar voluntariamente una ejecución del workflow existente:
```sh
python watchdog.py --dispatch --state-dir /ruta/local/dedicada/watchdog-paper2
```
No usar como servicio de recuperación automática hasta acreditar la puerta por vigilancia; una nueva ejecución del PAPER2 actual podría volver a entrar tras un hueco. No contratar alojamiento. No habilitar dinero real ni API FOMO. No usarlo para evadir límites de servicios. El token del operador, si ya existe, requiere permisos sobre Actions del repo; no se debe compartir ni imprimir.

El modo dispatch anota un intento local exclusivo y vuelve a comprobar estado antes de POST. Una aceptación de GitHub no prueba que el motor arrancó. Una respuesta ambigua se bloquea, no se reintenta automáticamente sobre el mismo source_run. Comprobar el resultado en Actions. Mantener el directorio de journal persistente y una sola instancia externa. No hay transacción distribuida entre la consulta y el POST: un disparo concurrente aún puede ocurrir; se conserva el grupo de concurrencia del lanzador.

## Evidencia local
17 pruebas unitarias, API falsa, incluyendo #382 omitido, #381 efectivo, hueco, datos negativos, paginación, deduplicación, carrera y timeout. No se ha hecho un POST real ni se ha probado el acceso remoto autenticado. Sin una sede independiente activa, el problema 24/7 sigue abierto. Próximo paso: auditoría de la puerta/collector rc2, prueba 24 h en sombra, y sede sin gastos decidida por Iban.
