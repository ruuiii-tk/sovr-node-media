# 00 · Fase 0 — Entorno de compilación, monorepo y hardware bare metal

- **Fecha:** 2026-12-13
- **Responsable:** Iván
- **Módulo ASIR relacionado:** ISO / FHW / SAD

## 1. Objetivo
Dejar preparado el monorepo Git compartido del equipo y el entorno de virtualización para compilar y validar **SOVR Node OS** antes de desplegarlo en hardware *bare metal*.

## 2. Entorno preparado y decisiones técnicas

### Almacenamiento y repositorio (Anfitrión macOS)
- Volumen `/Volumes/Dev` en **APFS sensible a mayúsculas/minúsculas** (447 GiB totales / 283 GiB libres) para evitar colisiones de nombres al manipular árboles Linux y paquetes Debian.
- Inicialización del monorepo en `/Volumes/Dev/SOVR Node` (`node-os/`, `backend/`, `perimeter/`, `web/`, `docs/`), excluyendo de Git archivos multimedia pesados (`SOVRnodeOS.mov`) e ISOs compiladas (`out/`).
- En la VM Debian 13 se clonará en ruta sin espacios (`~/sovr-node-media`) por compatibilidad estricta con `live-build` y `debootstrap`.

### Virtualización de compilación y pruebas (`VirtualBox 7.2.22`)
- **Anfitrión:** Mac con CPU Intel Core `i7-3632QM` (4 núcleos / 8 hilos), 16 GB RAM.
- **VM `SOVR-Builder`:** Debian 13 (`trixie`) `amd64` modo servidor minimal (sin entorno gráfico), acceso SSH por reenvío NAT en `127.0.0.1:2225 -> 22`.
- **VM `SOVR-Node-Test` (pruebas UEFI):** VirtualBox con **EFI habilitado** para validar `ZFSBootMenu` A/B, instalador `sovr-install` y tema Plymouth antes de grabar USB.

### Hardware *bare metal* x86_64 objetivo (agnóstico)
- **Equipo:** arquitectura x86_64 con firmware UEFI, ≥ 4 GB de RAM y almacenamiento SSD/NVMe; soporte multi-fabricante incluido en ISO (`amd64-microcode`, `intel-microcode` y firmware de GPU/red).
- **Ventajas operativas documentadas:** transcodificación VA-API vía `/dev/dri/renderD128` cuando exista GPU compatible y guardián automático de batería/SAI si el equipo expone `/sys/class/power_supply/BAT*`.

### Asset de identidad visual de arranque
- Archivo maestro `SOVRnodeOS.mov` (Apple ProRes 4444 con canal alfa, `7680×4320`, `6.53 s`, ~328 MB), mantenido fuera del historial Git y destinado a generar el tema optimizado de **Plymouth** (secuencia PNG reducida en `initramfs`).

## 3. Pruebas realizadas y evidencias
- Verificado sistema de archivos case-sensitive y espacio libre en `/Volumes/Dev`.
- Verificada conectividad TCP del puerto reenviado SSH `127.0.0.1:2225` hacia la VM Debian 13.
- Verificada exclusión correcta en `.gitignore` de `SOVRnodeOS.mov` y `out/` antes del commit inicial.
