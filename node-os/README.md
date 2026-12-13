# SOVR Node OS — Base Bare Metal (Iván)

Sistema operativo minimalista para servidor doméstico/soberano construido sobre **Debian 13 (`trixie`) `amd64`** con almacenamiento **OpenZFS**, entornos de arranque **A/B con `ZFSBootMenu`**, contenedores **Podman rootless**, panel **Cockpit Sovereign UI** y endurecimiento ASIR.

---

## Arquitectura de fases

| Fase | Carpeta(s) | Alcance técnico |
| :--- | :--- | :--- |
| **1. Base ISO + Branding** | `live-build/`, `branding/` | Receta `debian-live-build` minimal + identidad `SOVR Node OS` + menú `ZFSBootMenu` Sovereign TUI + animación `Plymouth` + transición a líneas `systemd`. |
| **2. Instalador + ZFS A/B** | `installer/` | Instalador TUI `sovr-install`: particionado GPT + ESP UEFI, pool `zroot` (`ROOT/sovr-A\|B` + `DATA/{mysql[16K],media[1M],containers,backups,home}`), doble copia `ZFSBootMenu`. |
| **3. CLI + Cockpit SOVR** | `cli/`, `cockpit-sovr/` | Comandos `sovr-be` (A/B), `sovr-status` (ZFS + batería + servicios), `sovr-ui` (`cage` Wayland kiosk al estilo `win` en DOS), `sovr-backup` + pestaña Cockpit `sovr-control`. |
| **4. Orquestación Podman** | `quadlets/` | Unidades `systemd` Quadlet rootless para MySQL/MariaDB, API Javalin, Nginx y motor multimedia sobre red interna privada. |
| **5. Hardening + Bare Metal** | `hardening/` | Firewall `nftables`, `AppArmor`, SSH por clave, auditoría `Lynis`, apagado limpio por batería <15% y perfil específico Acer Aspire A515-43. |

---

## Rebranding seguro sobre Debian 13

Se personaliza el nombre visible en boot, `/etc/issue`, `/etc/motd`, `/etc/os-release`, GRUB/live-menu, `ZFSBootMenu`, `Plymouth` y Cockpit manteniendo compatibilidad total de repositorios `apt` y `zfs-dkms`:
- `ID=sovr-node`
- `ID_LIKE=debian`
- `VERSION_CODENAME=trixie`
- Atribución explícita a Debian Project, OpenZFS, ZFSBootMenu, Podman, Cockpit y Plymouth en `os-release`, `motd` y documentación.

---

## Adaptaciones para Acer Aspire A515-43 (Ryzen 5 3500U · Vega 8 · 16 GB · SSD 120 GB)

1. **Modo servidor con tapa cerrada:** `logind.conf.d/sovr-server.conf` (`HandleLidSwitch=ignore`, `HandleLidSwitchExternalPower=ignore`, `IdleAction=ignore`) + parámetro de kernel `consoleblank=60`.
2. **Batería como SAI/UPS integrado:** monitorización de `/sys/class/power_supply/BAT*` en `sovr-status` / `sovr-control` y servicio de apagado limpio si baja del 15 % sin alimentación AC.
3. **Firmware `non-free-firmware` incluido en ISO:** `amd64-microcode`, `firmware-amd-graphics`, `mesa-va-drivers` (VA-API Vega 8), `firmware-realtek`, `firmware-atheros`, `firmware-iwlwifi`.
4. **Resiliencia UEFI InsydeH2O (Acer):** `sovr-install` copia `ZFSBootMenu` tanto a `/EFI/SOVR/zfsbootmenu.efi` (entrada NVRAM `"SOVR Node OS"`) como al fallback universal `/EFI/BOOT/BOOTX64.EFI`.
5. **Tuning ZFS SSD + 16 GB RAM:** `ashift=12`, `autotrim=on`, `atime=off`, `compression=zstd` y límite `zfs_arc_max=4294967296` (4 GiB) en `/etc/modprobe.d/zfs.conf`.
6. **Compatibilidad Wayland VM + Hardware real:** `sovr-ui` detecta entorno virtualizado (`systemd-detect-virt`) y aplica `WLR_RENDERER=pixman` en VirtualBox manteniendo aceleración DRM/KMS nativa en Ryzen/Vega 8.

---

## Cadena de arranque diseñada (`Boot Flow`)

1. **UEFI (`Acer` / `VirtualBox EFI`)** → carga `ZFSBootMenu`.
2. **`ZFSBootMenu` (Sovereign TUI)** → menú limpio en paleta `#101216` / `#0066CC` con selección instantánea de `sovr-A`, `sovr-B` o snapshots ZFS (timeout 3 s).
3. **`Plymouth` (desde `SOVRnodeOS.mov`)** → animación de entrada y salida renderizada a secuencia PNG compacta en `initramfs` mientras el kernel carga KMS + ZFS; transición final a líneas de progreso de `systemd` y prompt/estado `SOVR Node OS` en `tty1`.
