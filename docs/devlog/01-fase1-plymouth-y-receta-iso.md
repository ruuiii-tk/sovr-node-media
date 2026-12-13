# 01 · Fase 1 — Plymouth 50 Hz, CLI `sovr` y receta `live-build` minimal

- **Fecha:** 2026-12-13
- **Responsable:** Iván
- **Módulo ASIR relacionado:** ISO / ASO / SAD / FHW

## 1. Objetivo
Optimizar la VM de compilación, transformar el vídeo de identidad visual en un tema Plymouth nativo a 50 Hz y construir la receta modular en 3 capas para compilar la primera Live ISO arrancable de **SOVR Node OS**.

## 2. Trabajos realizados

### Optimización de `SOVR Builder` (VirtualBox macOS NEM)
- **Problema detectado:** La VM consumía ~297–400 % de CPU en el anfitrión macOS estando al 100 % *idle* en Debian (`load average 0,00`), debido a *spin-wait* en los hilos `EMT` con `paravirt=kvm`, `x2apic=on`, audio `CoreAudio`, USB y ventana GUI.
- **Solución:** Apagado limpio por ACPI, reconfiguración (`--apic=on --x86-x2apic=off --paravirt-provider=minimal --hpet=on --audio-enabled=off --usb=off --mouse=ps2`) y arranque *headless*.
- **Resultado medido:** Consumo total bajado a **12,8 % CPU** en reposo en macOS, con `clocksource=hpet` activo.

### Tema Plymouth `sovr-node` (50 Hz nativos + viewport dinámico)
- Re-exportado el maestro a 50 fps (`SOVRnodeOS50fps.mov`, 327 frames 8K ProRes 4444).
- Escaneo píxel a píxel real para extraer la caja exacta sin recortes (`5568×1760` frente al recorte erróneo de `cropdetect`), verificado matemáticamente con `top=0 bot=0 left=0 right=0` en los 327 frames.
- Separadas las fases definitivas: **163 frames** de entrada (`3,26 s`) y **65 frames** de salida (`1,30 s`).
- Generado el tema final en `1120×354` PNG escala de grises (4,1 MB totales) con escalado dinámico para 720p/1080p/1440p/4K/VM bajo el logo UEFI, retención estática del último frame con una sola línea centrada de estado `systemd` y disparo controlado mediante `sovr-plymouth-outro.service`.

### Receta `live-build` en 3 capas + CLI `sovr` + Hardening
- **`00-core-minimal`:** Kernel `6.12` + `zfs-dkms`/`zfs-initramfs`, `plymouth`, `dbus-broker`, `NetworkManager`, `amd64-microcode` + `intel-microcode` y firmwares AMD/Realtek/Wi-Fi.
- **`10-sovr-server-base`:** `openssh-server`, `nano`, `btop`, `tmux`, `nftables`, `apparmor`, `fail2ban`, `lynis`, `podman` rootless (`passt`), núcleo limpio de **Cockpit** tematizado en Sovereign UI y utilidades de disco/hardware.
- **Módulos bajo demanda en `/usr/local/bin/sovr`:** `sovr modules install ui` (`cage` + `firefox-esr --kiosk` + `policies.json`) y `sovr modules install tfg-media` (`wireguard-tools` + `mesa-va-drivers` VA-API + reglas `nftables` `443/51820`), manteniendo la base minimalista y reutilizable para otros servidores SOVR.
- **Perfiles hardware/SAI:** `logind.conf.d/sovr-server.conf` (tapa cerrada), `sovr-battery-guard.timer` (apagado limpio al 15 % de batería), `zfs_arc_max=4G` y `ip_unprivileged_port_start=80`.
