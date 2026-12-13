# Portal Web Cliente — Fran

Interfaz web orientada al usuario final bajo la identidad visual **Sovereign UI** (`IBM Plex Sans` + `JetBrains Mono`, alto contraste, cero telemetría).

## Flujos mínimos del portal
1. **Registro / Login + Pacta Clara:** alta transparente de usuario sin rastreadores externos.
2. **Pasarela de pago simulada:** selección de plan (`PASS_30D` o `PERPETUAL`), generación inmediata de clave prepago tipo tarjeta Steam (`SOVR-XXXX-XXXX-XXXX`).
3. **Canjeo de clave y panel de estado:** validación en un clic, cuenta atrás exacta de vigencia restante e historial.
4. **Catálogo y reproductor libre:** listado y reproducción protegida de contenido 100 % Creative Commons (*Blender Open Movies*).

Contrato exacto de peticiones y respuestas JSON en [`../docs/api-contract.md`](../docs/api-contract.md).
