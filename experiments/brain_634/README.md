# Brain 6.3.4 — laboratorio experimental
PAPER ONLY, 0 €, 0 entradas, sin API FOMO, ni firma ni órdenes. Freeze previo aprobado por Iban: dos capas, 512 MiB/24h y resto de criterios en frozen.json. El denominador de nacimientos es la unión observada en ventana de transporte común; no mide omitidos por ambos. Trades: firmas del programa, no trades decodificados; tres muestras fijas de 60 s por hora, RPC histórico independiente por método, no proveedor. Censura 429/muestra incompleta. Sin umbral nuevo de ratio: reportar numerador/denominador; muestras completas requeridas.
- compact.py: compresión sin pérdida de cuerpos JSON, referencias por recepción, bloques limitados con cadena SHA256 y censura ante desbordamiento; evaluador offline de puerta que nunca autoriza entradas. La compresión no preserva formato de bytes JSON original (sí estructura, contenido y recepción); el input conserva su hash.
- benchmark.py: reproduce captura histórica 6.3.2 verificada y conserva agregado de la versión precedente; compara tamaño de muestra de 17,181 s activos, proyecta los tres tramos crudos de 60 s por hora y agrega reserva no medida de RPC 2 MiB/h. No sustituye una hora live.
- exit_lab/: intención de stop enclavada en memoria, rutas indicativas y replay causal conservador; sin persistencia a disco ni ejecución real.
- historical/: 42 IDs originales identificados, sin equivalencia acreditada en 6.3.4; no se adopta contrato revisado histórico sin aprobación.
- INFRAESTRUCTURA.md: alternativas investigadas, no se contrató nada.

## Reproducción
Desde experiments/brain_634:
```sh
python -m unittest -v test_compact
python benchmark.py --predecessor ../brain_633 --input /ruta/CHAP_MUSE_6_3_2/evidence --out /ruta/nueva
cd exit_lab
REPLAY_422_ZIP=/ruta/PAPER2-422.zip python -m unittest -v test_exit_634
python classify_422.py /ruta/PAPER2-422.zip /ruta/evidencia_nueva
```
Dependencia del colector anterior: websockets==16.0. No hay integración live del nuevo archivador todavía; no ejecutar la CLI live 6.3.3 heredada como si acreditase los límites 6.3.4. No corrida 1h/24h. Se necesita integrar el escritor, probar con fuente real y auditor independiente en host aprobado. El módulo gate es asesor offline y no un certificado operativo.
