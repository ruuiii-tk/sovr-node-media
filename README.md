# SOVR Node Media — Proyecto Intermodular 2º ASIR

**IES Francisco de Quevedo (Madrid)** · Equipo: **Iván**, **Mario** y **Fran**

Plataforma soberana de streaming multimedia en hardware propio (*bare metal*) con acceso mediante **claves prepago con vigencia temporal o permanente**, desplegada sobre **SOVR Node OS** (Debian 13 `trixie` minimal + OpenZFS + entornos A/B con `ZFSBootMenu` + contenedores Podman rootless).

---

## Estructura del monorepo

```text
sovr-node-media/
├── node-os/          # Iván — SOVR Node OS (Debian 13, live-build, ZFS A/B, ZFSBootMenu,
│                     #        sovr-install, Plymouth, Cockpit SOVR UI, CLI sovr-*, Quadlets, hardening)
├── backend/          # Mario — API REST (Java 21 LTS + Maven + Javalin) y esquema MySQL 8.4 / MariaDB 11
├── perimeter/        # Fran  — Nginx TLS proxy inverso, auth_request / Jellyfin, Fail2Ban, WireGuard VPN
├── web/              # Fran  — Portal cliente Sovereign UI (Pacta Clara, pago simulado, canjeo, player CC)
└── docs/             # Equipo — Contrato API, matriz de RAs ASIR y diario técnico devlog/ (Cap. 5 memoria)
```

---

## Flujo de trabajo en Git

- **`main`**: rama estable e integrable en cualquier momento.
- **Ramas por área** (para evitar conflictos entre los tres):
  - `os/<tarea>` → `node-os/` (Iván)
  - `backend/<tarea>` → `backend/` (Mario)
  - `perimeter/<tarea>` → `perimeter/` (Fran)
  - `web/<tarea>` → `web/` (Fran)
  - `docs/<tarea>` → `docs/` (todos)
- Cada hito relevante debe añadir una entrada breve en [`docs/devlog/`](docs/devlog/README.md) con comandos, capturas/evidencias y errores resueltos para redactar el Capítulo 5 de la memoria sin esfuerzo al final.

> [!IMPORTANT]
> **Aviso crítico sobre rutas con espacios en Linux (`SOVR-Builder`):**
> En macOS este directorio vive en `/Volumes/Dev/SOVR Node`, pero dentro de la VM Debian 13 (`SOVR-Builder`) clona el repositorio **siempre en una ruta sin espacios**, por ejemplo:
> ```bash
> git clone <URL_DEL_REPO> ~/sovr-node-media
> ```
> Las herramientas `live-build` y `debootstrap` fallan si `PWD` contiene espacios.

---

## Regla legal de contenido multimedia

Todas las pruebas, capturas, demostraciones en vivo y el vídeo de defensa utilizan **exclusivamente cine y cortometrajes libres Creative Commons / dominio público** (colección *Blender Open Movies*: *Big Buck Bunny*, *Sintel*, *Tears of Steel*, *Charge*). Cero material con copyright en el repositorio o en la defensa.

---

## Atribución transparente de software libre base

**SOVR Node OS** es un ensamblado técnico e identidad visual propia construido sobre software libre de terceros, manteniendo compatibilidad total con repositorios Debian (`ID_LIKE=debian`, `VERSION_CODENAME=trixie`) y dando crédito explícito en documentación y sistema a:
- **Debian 13 (`trixie`)** y herramientas `live-build` / `debootstrap`
- **OpenZFS** y **ZFSBootMenu**
- **Podman**, **systemd**, **Cockpit** y **Plymouth**
- **Java 21 (OpenJDK)**, **Maven**, **Javalin**, **MySQL / MariaDB**, **Nginx**, **Fail2Ban** y **WireGuard**
