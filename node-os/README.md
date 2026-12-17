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
| **5. Hardening + Bare Metal** | `hardening/` | Firewall `nftables`, `AppArmor`, SSH por clave, sandboxing `systemd`, auditoría `Lynis` y apagado limpio automático si existe batería/SAI (<15%). |

---

## Rebranding seguro sobre Debian 13

Se personaliza el nombre visible en boot, `/etc/issue`, `/etc/motd`, `/etc/os-release`, GRUB/live-menu, `ZFSBootMenu`, `Plymouth` y Cockpit manteniendo compatibilidad total de repositorios `apt` y `zfs-dkms`:
- `ID=sovr-node`
- `ID_LIKE=debian`
- `VERSION_CODENAME=trixie`
- Atribución explícita a Debian Project, OpenZFS, ZFSBootMenu, Podman, Cockpit y Plymouth en `os-release`, `motd` y documentación.

---

## Adaptaciones universales para hardware bare metal x86_64

1. **Modo servidor sin suspensión:** `logind.conf.d/sovr-server.conf` (`HandleLidSwitch=ignore`, `HandleLidSwitchExternalPower=ignore`, `IdleAction=ignore`) + parámetro de kernel `consoleblank=300`.
2. **Soporte condicional de batería/SAI:** monitorización de `/sys/class/power_supply/BAT*` en `sovr status` / `sovr-control` y servicio de apagado limpio si baja del 15 % sin alimentación AC.
3. **Firmware `non-free-firmware` multi-fabricante incluido en ISO:** `amd64-microcode`, `intel-microcode`, `firmware-amd-graphics`, `mesa-va-drivers` (aceleración VA-API), `firmware-realtek`, `firmware-atheros`, `firmware-iwlwifi`.
4. **Resiliencia UEFI universal:** `sovr-install` copia `ZFSBootMenu` tanto a `/EFI/SOVR/zfsbootmenu.efi` (entrada NVRAM `"SOVR Node OS"`) como al fallback estándar `/EFI/BOOT/BOOTX64.EFI`.
5. **Tuning ZFS para servidores:** `ashift=12`, `autotrim=on`, `atime=off`, `compression=zstd` y límite `zfs_arc_max=4294967296` (4 GiB) en `/etc/modprobe.d/sovr-zfs.conf`.
6. **Compatibilidad Wayland VM + Hardware real:** `sovr ui` detecta entorno virtualizado (`systemd-detect-virt`) y aplica renderizado software seguro en VM manteniendo aceleración DRM/KMS nativa en hardware real.

---

## Cadena de arranque diseñada (`Boot Flow`)

1. **UEFI (`Hardware bare metal` / `VirtualBox EFI`)** → carga `ZFSBootMenu`.
2. **`ZFSBootMenu` (Sovereign TUI)** → menú limpio en paleta `#101216` / `#0066CC` con selección instantánea de `sovr-A`, `sovr-B` o snapshots ZFS (timeout 3 s).
3. **`Plymouth` (desde `SOVRnodeOS.mov`)** → animación de entrada y salida renderizada a secuencia PNG compacta en `initramfs` mientras el kernel carga KMS + ZFS; transición final a líneas de progreso de `systemd` y prompt/estado `SOVR Node OS` en `tty1`.
