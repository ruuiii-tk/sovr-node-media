# 02 · Fase 2 — Instalador offline `sovr-install`, OpenZFS A/B y `ZFSBootMenu`

- **Fecha:** 2026-12-14
- **Responsable:** Iván
- **Módulo ASIR relacionado:** ISO / ASO / SAD / FHW

## 1. Validación visual de Fase 1 y ajustes aplicados
- Verificado en VirtualBox EFI arranque real con captura BGRT del logotipo de VirtualBox + animación `SOVR nodeOS` a 50 Hz + línea única de `systemd` + login automático limpio en `tty1`.
- **Correcciones integradas en esta iteración:**
  - Centrado horizontal dinámico de `bgrt_img` en `sovr-node.script` tras la transición `1024×768 → 1280×800`.
  - Pre-generación de certificado Cockpit y perfil efímero en `sovr ui` sin `--private-window` ni renderizado WebRender GPU en entornos virtualizados.
  - Activación explícita de `apparmor=1 security=apparmor` en arranque y corrección del doble estado en `sovr doctor`.

## 2. Arquitectura del instalador offline `sovr-install` + `sovr ab`
- **Instalador TUI (`whiptail`)** en `/usr/local/sbin/sovr-install` (`sudo sovr install`):
  - Pacta Clara y atribución transparente de software libre base.
  - Selección regional (idioma `es_ES.UTF-8`/`en_US.UTF-8`, teclado `es`/`us`, zona horaria), topología OpenZFS (**1 disco** o **Mirror RAID-1 de 2 discos**) y usuario administrador con bloqueo de `root`.
  - Particionado GPT (`512M` `EF00` + `BF00` ZFS), pool `zroot` (`ashift=12`, `autotrim=on`, `compression=zstd`, `compatibility=openzfs-2.2-linux`) y separación estricta `zroot/ROOT/sovr-A|B` frente a `zroot/DATA/{home,containers,mysql[16K],media[1M],backups}`.
  - Clonado 100 % offline desde `filesystem.squashfs`, purga de paquetes exclusivos Live, creación de clon base `@base-install → zroot/ROOT/sovr-B` y despliegue de **`ZFSBootMenu v3.1.0`** en doble ruta (`/EFI/SOVR/zfsbootmenu.efi` + fallback UEFI universal `/EFI/BOOT/BOOTX64.EFI`).
- **Gestión CLI A/B (`sovr ab`):** `status`, `list`, `clone`, `activate`, `rollback` y `delete` completos sobre `zroot/ROOT/*`.
