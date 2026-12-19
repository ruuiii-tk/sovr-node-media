#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NODE_OS_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${NODE_OS_DIR}/.." && pwd)"
WORK_DIR="${SCRIPT_DIR}/work"
OUT_DIR="${REPO_ROOT}/out"
ZBM_CACHE_DIR="${SCRIPT_DIR}/.zbm-cache"
ZBM_EFI="${ZBM_CACHE_DIR}/zfsbootmenu.efi"
ZBM_URL="https://github.com/zbm-dev/zfsbootmenu/releases/download/v3.1.0/zfsbootmenu-release-x86_64-v3.1.0-linux6.12.EFI"
ISO_NAME="SOVR-Node-OS-1.2-amd64.iso"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: build-iso.sh debe ejecutarse como root (usa: sudo ./build-iso.sh)." >&2
  exit 1
fi

case "$SCRIPT_DIR" in
  *" "*)
    echo "ERROR: La ruta contiene espacios ($SCRIPT_DIR). Clona el repo en ~/sovr-node-media antes de compilar." >&2
    exit 1
    ;;
esac

command -v lb >/dev/null 2>&1 || { echo "ERROR: live-build (lb) no instalado." >&2; exit 1; }

CACHE_SAVE="${SCRIPT_DIR}/.lb-cache-saved"
echo "=== [1/4] Preparando directorio limpio de compilación: ${WORK_DIR} ==="
if [ -d "${WORK_DIR}/chroot/proc" ]; then
  umount -lf "${WORK_DIR}/chroot/"{proc,sys,dev/pts,dev} 2>/dev/null || true
fi
if [ -d "${WORK_DIR}/cache" ]; then
  rm -rf "${CACHE_SAVE}"
  mv "${WORK_DIR}/cache" "${CACHE_SAVE}"
fi
rm -rf "${WORK_DIR}"
mkdir -p "${WORK_DIR}" "${OUT_DIR}"
if [ -d "${CACHE_SAVE}" ]; then
  mv "${CACHE_SAVE}" "${WORK_DIR}/cache"
fi
cd "${WORK_DIR}"

echo "=== [2/4] Configurando Debian 13 (trixie) minimal con live-build ==="
lb config \
  --distribution trixie \
  --parent-distribution trixie \
  --architectures amd64 \
  --binary-image iso-hybrid \
  --bootloaders "grub-pc,grub-efi" \
  --apt-recommends false \
  --debootstrap-options "--variant=minbase" \
  --archive-areas "main contrib non-free-firmware" \
  --parent-archive-areas "main contrib non-free-firmware" \
  --firmware-chroot false \
  --firmware-binary false \
  --debian-installer none \
  --memtest none \
  --checksums sha256 \
  --iso-application "SOVR Node OS 1.2" \
  --iso-publisher "SOVR Systems" \
  --iso-volume "SOVR_NODE_OS" \
  --bootappend-live "boot=live components noprompt quiet splash loglevel=3 apparmor=1 security=apparmor init_on_alloc=1 slab_nomerge randomize_kstack_offset=on vsyscall=none pti=on consoleblank=0 hostname=sovr-node username=sovr locales=es_ES.UTF-8 keyboard-layouts=es"

echo "=== [3/4] Inyectando listas de paquetes, CLI sovr, instalador, hardening y branding ==="
mkdir -p \
  "${ZBM_CACHE_DIR}" \
  config/package-lists \
  config/hooks/live \
  config/bootloaders/grub-pc \
  config/includes.chroot/usr/local/bin \
  config/includes.chroot/usr/local/sbin \
  config/includes.chroot/usr/local/lib/sovr \
  config/includes.chroot/usr/local/src \
  config/includes.chroot/usr/share/sovr-node \
  config/includes.chroot/etc/systemd/logind.conf.d \
  config/includes.chroot/etc/systemd/coredump.conf.d \
  config/includes.chroot/etc/sysctl.d \
  config/includes.chroot/etc/modprobe.d \
  config/includes.chroot/etc/nftables.d \
  config/includes.chroot/etc/ssh/sshd_config.d \
  config/includes.chroot/etc/fail2ban/jail.d \
  config/includes.chroot/etc/fail2ban/filter.d \
  config/includes.chroot/etc/security/limits.d \
  config/includes.chroot/etc/security/pwquality.conf.d \
  config/includes.chroot/usr/share/pam-configs \
  config/includes.chroot/etc/aide/aide.conf.d \
  config/includes.chroot/etc/apt \
  config/includes.chroot/etc/apt/sources.list.d \
  config/includes.chroot/etc/usbguard \
  config/includes.chroot/etc/lynis \
  config/includes.chroot/etc/audit/rules.d \
  config/includes.chroot/etc/profile.d \
  config/includes.chroot/etc/initramfs-tools/hooks \
  config/includes.chroot/etc/initramfs-tools/scripts/init-top \
  config/includes.chroot/etc/cockpit \
  config/includes.chroot/usr/share/sovr-node/cockpit-overrides \
  config/includes.chroot/usr/share/cockpit/sovr-control \
  config/includes.chroot/usr/share/cockpit/branding/default \
  config/includes.chroot/usr/share/cockpit/branding/sovr-node \
  config/includes.chroot/usr/share/plymouth/themes/sovr-node \
  config/includes.chroot/etc/systemd/system

cp -a "${SCRIPT_DIR}/package-lists/"*.list.chroot config/package-lists/
cp -a "${SCRIPT_DIR}/hooks/"*.hook.chroot config/hooks/live/
chmod +x config/hooks/live/*.hook.chroot

cp -a /usr/share/live/build/bootloaders/grub-pc/* config/bootloaders/grub-pc/
cp -a "${SCRIPT_DIR}/grub/"*.cfg config/bootloaders/grub-pc/

# CLI, instalador offline, ZFSBootMenu UEFI y guardián de batería
install -m 0755 "${NODE_OS_DIR}/cli/sovr" config/includes.chroot/usr/local/bin/sovr
install -m 0755 "${NODE_OS_DIR}/cli/sovr-ui-viewer.py" config/includes.chroot/usr/local/lib/sovr/sovr-ui-viewer.py
install -m 0755 "${NODE_OS_DIR}/installer/sovr-install" config/includes.chroot/usr/local/sbin/sovr-install
install -m 0755 "${NODE_OS_DIR}/installer/sovr-install-tui.py" config/includes.chroot/usr/local/lib/sovr/sovr-install-tui.py
install -m 0644 "${NODE_OS_DIR}/installer/sovr_catalog.py" config/includes.chroot/usr/local/lib/sovr/sovr_catalog.py
install -m 0644 "${NODE_OS_DIR}/installer/sovr-autoinstall.example.yaml" config/includes.chroot/usr/share/sovr-node/sovr-autoinstall.example.yaml
if [ ! -s "${ZBM_EFI}" ]; then
  echo "Descargando ZFSBootMenu v3.1.0 (linux 6.12)..."
  curl -fL --retry 3 -o "${ZBM_EFI}" "${ZBM_URL}"
fi
install -m 0644 "${ZBM_EFI}" config/includes.chroot/usr/share/sovr-node/zfsbootmenu.efi
install -m 0755 "${NODE_OS_DIR}/hardening/battery-guard/sovr-battery-guard.sh" config/includes.chroot/usr/local/sbin/sovr-battery-guard
cp -a "${NODE_OS_DIR}/hardening/battery-guard/"*.service config/includes.chroot/etc/systemd/system/
cp -a "${NODE_OS_DIR}/hardening/battery-guard/"*.timer config/includes.chroot/etc/systemd/system/
install -m 0755 "${NODE_OS_DIR}/hardening/aide/sovr-aide-check.sh" config/includes.chroot/usr/local/sbin/sovr-aide-check
cp -a "${NODE_OS_DIR}/hardening/aide/"*.service config/includes.chroot/etc/systemd/system/
cp -a "${NODE_OS_DIR}/hardening/aide/"*.timer config/includes.chroot/etc/systemd/system/

# Hardening y tuning hardware bare metal
cp -a "${NODE_OS_DIR}/hardening/logind.conf.d/"*.conf config/includes.chroot/etc/systemd/logind.conf.d/
cp -a "${NODE_OS_DIR}/hardening/coredump/"*.conf config/includes.chroot/etc/systemd/coredump.conf.d/
cp -a "${NODE_OS_DIR}/hardening/sysctl.d/"*.conf config/includes.chroot/etc/sysctl.d/
cp -a "${NODE_OS_DIR}/hardening/modprobe.d/"*.conf config/includes.chroot/etc/modprobe.d/
cp -a "${NODE_OS_DIR}/hardening/ssh/"*.conf config/includes.chroot/etc/ssh/sshd_config.d/
cp -a "${NODE_OS_DIR}/hardening/fail2ban/sovr.local" config/includes.chroot/etc/fail2ban/jail.d/
install -m 0644 "${NODE_OS_DIR}/hardening/fail2ban/filter.d/sovr-cockpit.conf" config/includes.chroot/etc/fail2ban/filter.d/sovr-cockpit.conf
install -m 0644 "${NODE_OS_DIR}/hardening/fail2ban/jail.local" config/includes.chroot/etc/fail2ban/jail.local
cp -a "${NODE_OS_DIR}/hardening/limits/"*.conf config/includes.chroot/etc/security/limits.d/
install -m 0644 "${NODE_OS_DIR}/hardening/pam/90-sovr-pwquality.conf" config/includes.chroot/etc/security/pwquality.conf.d/90-sovr-pwquality.conf
install -m 0644 "${NODE_OS_DIR}/hardening/pam/faillock.conf" config/includes.chroot/etc/security/faillock.conf
cp -a "${NODE_OS_DIR}/hardening/pam/pam-configs/"* config/includes.chroot/usr/share/pam-configs/
install -m 0644 "${NODE_OS_DIR}/hardening/aide/99_sovr_exclude" config/includes.chroot/etc/aide/aide.conf.d/99_sovr_exclude
install -m 0644 "${NODE_OS_DIR}/hardening/apt/listchanges.conf" config/includes.chroot/etc/apt/listchanges.conf
install -m 0644 "${NODE_OS_DIR}/hardening/apt/sovr-backports.sources" config/includes.chroot/etc/apt/sources.list.d/sovr-backports.sources
install -m 0644 "${NODE_OS_DIR}/hardening/lynis/custom.prf" config/includes.chroot/etc/lynis/custom.prf
install -m 0600 "${NODE_OS_DIR}/hardening/usbguard/rules.conf" config/includes.chroot/etc/usbguard/rules.conf
install -m 0640 "${NODE_OS_DIR}/hardening/audit/90-sovr-audit.rules" config/includes.chroot/etc/audit/rules.d/90-sovr-audit.rules
install -m 0644 "${NODE_OS_DIR}/hardening/profile.d/90-sovr-shell.sh" config/includes.chroot/etc/profile.d/90-sovr-shell.sh
cp -a "${NODE_OS_DIR}/hardening/systemd/"*.service.d config/includes.chroot/etc/systemd/system/
cp -a "${NODE_OS_DIR}/hardening/nftables/nftables.conf" config/includes.chroot/etc/nftables.conf

# Branding OS y Cockpit
cp -a "${NODE_OS_DIR}/branding/os/os-release" config/includes.chroot/etc/os-release
cp -a "${NODE_OS_DIR}/branding/os/issue" config/includes.chroot/etc/issue
cp -a "${NODE_OS_DIR}/branding/os/issue.net" config/includes.chroot/etc/issue.net
cp -a "${NODE_OS_DIR}/branding/os/motd" config/includes.chroot/etc/motd
cp -a "${NODE_OS_DIR}/branding/os/issue.installed" config/includes.chroot/usr/share/sovr-node/issue.installed
cp -a "${NODE_OS_DIR}/branding/os/motd.installed" config/includes.chroot/usr/share/sovr-node/motd.installed
cp -a "${NODE_OS_DIR}/branding/os/initramfs-modules" config/includes.chroot/etc/initramfs-tools/modules
cp -a "${NODE_OS_DIR}/branding/cockpit/cockpit.conf" config/includes.chroot/etc/cockpit/cockpit.conf
cp -a "${NODE_OS_DIR}/branding/cockpit/overrides/"*.override.json config/includes.chroot/usr/share/sovr-node/cockpit-overrides/
cp -a "${NODE_OS_DIR}/branding/cockpit/overrides/"*.override.json config/includes.chroot/etc/cockpit/
rsync -a --delete "${NODE_OS_DIR}/cockpit/sovr-control/" config/includes.chroot/usr/share/cockpit/sovr-control/
for bdir in default sovr-node; do
  cp -a "${NODE_OS_DIR}/branding/cockpit/branding.css" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/logo.svg" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/logo.png" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/favicon.svg" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/favicon.ico" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/apple-touch-icon.png" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/sovr-intro.png" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/sovr-intro.webp" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
  cp -a "${NODE_OS_DIR}/branding/cockpit/sovr-logo-static.png" "config/includes.chroot/usr/share/cockpit/branding/${bdir}/"
done

# Tema Plymouth sovr-node + extractor UEFI BGRT
rsync -a --delete "${NODE_OS_DIR}/branding/plymouth/theme/" config/includes.chroot/usr/share/plymouth/themes/sovr-node/
cp -a "${NODE_OS_DIR}/branding/plymouth/bgrt/sovr-bgrt-prep.c" config/includes.chroot/usr/local/src/
install -m 0755 "${NODE_OS_DIR}/branding/plymouth/bgrt/initramfs-hook-sovr-bgrt" config/includes.chroot/etc/initramfs-tools/hooks/sovr-bgrt
install -m 0755 "${NODE_OS_DIR}/branding/plymouth/bgrt/initramfs-init-top-sovr-bgrt" config/includes.chroot/etc/initramfs-tools/scripts/init-top/sovr-bgrt

echo "=== [4/4] Compilando ISO con lb build ==="
lb build 2>&1 | tee "${WORK_DIR}/build.log"

BUILT_ISO="$(ls -1 "${WORK_DIR}/"*.iso 2>/dev/null | head -n 1 || true)"
if [ -z "$BUILT_ISO" ] || [ ! -f "$BUILT_ISO" ]; then
  echo "ERROR: No se generó ninguna ISO en ${WORK_DIR}. Revisa ${WORK_DIR}/build.log." >&2
  exit 1
fi

mv -f "$BUILT_ISO" "${OUT_DIR}/${ISO_NAME}"
(cd "${OUT_DIR}" && sha256sum "${ISO_NAME}" > "${ISO_NAME}.sha256")
ls -lh "${OUT_DIR}/${ISO_NAME}"

if mountpoint -q /media/sf_out 2>/dev/null; then
  cp -f "${OUT_DIR}/${ISO_NAME}" "${OUT_DIR}/${ISO_NAME}.sha256" /media/sf_out/
  echo "Copiada también a carpeta compartida /media/sf_out/"
fi
