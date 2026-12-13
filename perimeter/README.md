# Perímetro de Red y Seguridad — Fran

Módulo de exposición segura del servidor bare metal: terminación TLS, proxy inverso, bloqueo de enlaces directos al streaming, defensa contra fuerza bruta y acceso remoto por VPN.

## Responsabilidades
- **Nginx TLS (puerto `443`):** proxy inverso hacia el portal estático (`web/`) y hacia la API Javalin (`backend/`, solo accesible por red privada interna).
- **Protección del streaming:** integración mediante `auth_request` + `X-Accel-Redirect` (o enlace con API de Jellyfin según decisión final de equipo).
- **Fail2Ban:** jails para Nginx / intentos de fuerza bruta y reintentos inválidos de claves.
- **WireGuard VPN (puerto `51820/UDP`) + DNS local:** túnel seguro para administración remota (Cockpit/SSH) y acceso desde los clientes físicos SOVR (Galaxy S10+, A50 y Tab 3 `santos10wifi`).
