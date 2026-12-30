# Sede de coste cero, 30/12/2026
No cuenta creada, ningún servicio contratado, ni workflow lanzado.

- GitHub Codespaces: candidato adicional para la prueba aislada de 1h. Cuenta personal Free incluye 120 core-hours y 15 GB-month. En VM de dos núcleos una hora consume aproximadamente dos core-hours, más preparación y almacenamiento. Requiere comprobar cuota restante y bloqueo efectivo de cobros, autorización de Iban, timeout de al menos 90 minutos, red y disco. Máximo de vida 12h según documentación consultada; no solución continua 24h. https://docs.github.com/en/billing/concepts/product-billing/github-codespaces ; https://docs.github.com/en/codespaces/setting-your-user-preferences/setting-your-timeout-period-for-github-codespaces
- Render Free: sueño tras 15 min sin tráfico entrante y disco efímero tras reinicio; no apto para persistencia, no diseñar keepalive artificial. https://render.com/docs/free
- GitHub Actions: limitación temporal y schedule no garantizado según revisión previa 6.3.4; no tocar sus workflows.
- Google Compute Engine free tier: posible cuota con facturación y riesgo de exceso; no contratar ni activar sin garantía coste cero. Oracle descartado expresamente.
- Equipo ya disponible de Iban: candidato preferido para prueba aislada de 1h, sin nueva suscripción; confirmar disponibilidad, suspensión desactivada, permiso red, 1 GiB libre, supervisión y consumo eléctrico aceptado (no es literalmente de coste cero si añade consumo). Taller no 24/7 por horario 05:30–15:00. No se presupone otro equipo.
- Entorno actual efímero y red restringida; no sede autorizada. Prueba live 1h no ejecutada. 24h bloqueada. No se considera la ejecución de laboratorio ni el replay validación live.

Preflight: consentimiento explícito de sede y coste incremental, uptime de host y reloj UTC/monotónico, DNS/TLS/WS de solo lectura y RPC público (sin API FOMO); cuotas verificadas, prueba disco/fsync/reinicio, comprobar que no existe salida previa, límites frozen sin edición; auditoría independiente posterior de 1h.
