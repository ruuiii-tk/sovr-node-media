#!/usr/bin/env python3
"""SOVR Node OS 1.2 — Instalador TUI moderno (curses, propósitos, YAML y log en vivo)."""

from __future__ import annotations

import curses
import ipaddress
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

for _cat_dir in (os.path.dirname(os.path.abspath(__file__)), "/usr/local/lib/sovr"):
    if os.path.isdir(_cat_dir) and _cat_dir not in sys.path:
        sys.path.insert(0, _cat_dir)

import sovr_catalog  # noqa: E402


STEPS = [
    ("Bienvenida y Pacta Clara", "Licencias de software libre"),
    ("Idioma y Zona", "Locale, teclado y reloj"),
    ("Red del Servidor", "DHCP automático o IP estática"),
    ("Discos OpenZFS", "Topología single / mirror"),
    ("Identidad y Acceso", "Hostname y usuario sudo"),
    ("Propósito del Servidor", "Perfil, catálogo o YAML"),
    ("Catálogo y Hardware", "Módulos, paquetes y VBox GA"),
    ("Confirmación Final", "Resumen antes de formatear"),
    ("Instalando", "Despliegue A/B y ZFSBootMenu"),
]

TOTAL_APPLY_PHASES = 8
APPLY_PHASES = [
    "Cargando módulo OpenZFS y preparando discos",
    "Particionando GPT (EFI + OpenZFS)",
    "Creando pool zroot y datasets A/B + DATA",
    "Clonando sistema base desde Live squashfs",
    "Configurando sistema, red y usuario admin",
    "Módulos, perfiles online e initramfs + BGRT",
    "Instalando gestor UEFI ZFSBootMenu",
    "Creando clon espejo sovr-B y cerrando pool",
]

LOCALE_OPTS = [("es_ES.UTF-8", "Español (España)"), ("en_US.UTF-8", "English (US)")]
KEYMAP_OPTS = [("es", "Español (ES)"), ("us", "Inglés (US)")]
TZ_OPTS = [
    ("Europe/Madrid", "Europa / Madrid"),
    ("Atlantic/Canary", "Canarias"),
    ("UTC", "UTC"),
]
BRAILLE_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


def detect_dmi_info() -> dict[str, str]:
    """Lee fabricante y modelo desde DMI para identificar VM o bare metal."""
    fields = {}
    base = "/sys/class/dmi/id"
    for name in ("sys_vendor", "product_name", "board_name"):
        try:
            with open(os.path.join(base, name), "r", encoding="utf-8", errors="ignore") as fh:
                fields[name] = fh.read().strip()
        except OSError:
            fields[name] = ""
    return fields


def detect_virtualbox(dmi: dict[str, str] | None = None, virt_hint: str | None = None) -> tuple[bool, str]:
    """Detecta si el equipo se ejecuta dentro de Oracle VirtualBox."""
    dmi = dmi if dmi is not None else detect_dmi_info()
    combined = " ".join([dmi.get("sys_vendor", ""), dmi.get("product_name", ""), dmi.get("board_name", "")]).lower()
    if "virtualbox" in combined or "innotek" in combined:
        label = " / ".join(p for p in (dmi.get("sys_vendor", ""), dmi.get("product_name", "")) if p)
        return True, label or "Oracle VirtualBox"

    if virt_hint is None:
        try:
            res = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=2)
            virt_hint = res.stdout.strip().lower()
        except (OSError, subprocess.SubprocessError):
            virt_hint = ""
    if virt_hint == "oracle":
        return True, "Oracle VirtualBox"

    label = " / ".join(p for p in (dmi.get("sys_vendor", ""), dmi.get("product_name", "")) if p)
    return False, label or "Hardware estándar"


def detect_vmware(dmi: dict[str, str] | None = None, virt_hint: str | None = None) -> tuple[bool, str]:
    """Detecta si el equipo se ejecuta dentro de VMware Fusion / Workstation / ESXi."""
    dmi = dmi if dmi is not None else detect_dmi_info()
    combined = " ".join([dmi.get("sys_vendor", ""), dmi.get("product_name", ""), dmi.get("board_name", "")]).lower()
    if "vmware" in combined:
        label = " / ".join(p for p in (dmi.get("sys_vendor", ""), dmi.get("product_name", "")) if p)
        return True, label or "VMware Virtual Platform"

    if virt_hint is None:
        try:
            res = subprocess.run(["systemd-detect-virt"], capture_output=True, text=True, timeout=2)
            virt_hint = res.stdout.strip().lower()
        except (OSError, subprocess.SubprocessError):
            virt_hint = ""
    if virt_hint == "vmware":
        return True, "VMware Virtual Platform"

    label = " / ".join(p for p in (dmi.get("sys_vendor", ""), dmi.get("product_name", "")) if p)
    return False, label or "Hardware estándar"


def detect_active_network() -> tuple[str, str, str]:
    """Devuelve (interfaz, ip_cidr, gateway) activa si existe."""
    iface, cidr, gw = "enp0s3", "", ""
    try:
        route = subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True, timeout=2)
        for line in route.stdout.splitlines():
            parts = line.split()
            if "via" in parts and "dev" in parts:
                gw = parts[parts.index("via") + 1]
                iface = parts[parts.index("dev") + 1]
                break
        if iface:
            addr = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", iface], capture_output=True, text=True, timeout=2)
            m = re.search(r"\binet\s+(\d+\.\d+\.\d+\.\d+/\d+)", addr.stdout)
            if m:
                cidr = m.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return iface, cidr, gw


def parse_lsblk_disks(raw_output: str, live_parent: str = "") -> list[dict[str, str]]:
    """Parsea la salida tabular de lsblk en discos seleccionables."""
    disks: list[dict[str, str]] = []
    for line in raw_output.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split("|")
        if len(parts) < 5:
            continue
        name, size, model, tran, dtype = [p.strip() for p in parts[:5]]
        if dtype != "disk" or re.search(r"/(loop|sr|ram|zram)", name):
            continue
        if live_parent and name == live_parent:
            continue
        disks.append(
            {
                "path": name,
                "size": size or "?",
                "model": model or "Disco",
                "tran": tran or "local",
            }
        )
    return disks


def list_target_disks() -> list[dict[str, str]]:
    """Lista discos físicos disponibles excluyendo el medio Live."""
    live_parent = ""
    try:
        src = subprocess.run(["findmnt", "-n", "-o", "SOURCE", "/run/live/medium"], capture_output=True, text=True, timeout=2).stdout.strip()
        if src.startswith("/dev/"):
            pk = subprocess.run(["lsblk", "-no", "PKNAME", src], capture_output=True, text=True, timeout=2).stdout.strip().splitlines()
            if pk:
                live_parent = f"/dev/{pk[0].strip()}"
        cmd = ["lsblk", "-d", "-n", "-p", "-P", "-o", "NAME,SIZE,MODEL,TRAN,TYPE"]
        raw = subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout
        lines = []
        for row in raw.splitlines():
            kv = dict(re.findall(r'(\w+)="([^"]*)"', row))
            lines.append("|".join(kv.get(k, "") for k in ("NAME", "SIZE", "MODEL", "TRAN", "TYPE")))
        return parse_lsblk_disks("\n".join(lines), live_parent)
    except (OSError, subprocess.SubprocessError):
        return []


def validate_hostname(val: str) -> str | None:
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,62}$", val):
        return "Usa solo minúsculas, números y guiones (ej. sovr-node)."
    return None


def validate_username(val: str) -> str | None:
    if val == "root" or not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", val):
        return "Usuario inválido; usa minúsculas/números y nunca 'root'."
    return None


def validate_cidr(val: str) -> str | None:
    try:
        iface = ipaddress.IPv4Interface(val.strip())
        if iface.network.prefixlen in (0, 32):
            return "Incluye prefijo de subred válido, ej. 192.168.1.50/24."
        return None
    except ValueError:
        return "IP/CIDR inválido (ej. 192.168.1.50/24)."


def validate_ipv4(val: str) -> str | None:
    try:
        ipaddress.IPv4Address(val.strip())
        return None
    except ValueError:
        return "Dirección IPv4 inválida (ej. 192.168.1.1)."


def validate_dns_list(val: str) -> str | None:
    tokens = [t for t in re.split(r"[\s,;]+", val.strip()) if t]
    if not tokens:
        return "Indica al menos un servidor DNS (ej. 1.1.1.1)."
    for tok in tokens:
        if validate_ipv4(tok):
            return f"DNS inválido: {tok}"
    return None


def hash_password_openssl(password: str) -> str:
    """Genera hash SHA-512 mediante openssl passwd -6 para exportar YAML sin texto plano."""
    if not password:
        return ""
    try:
        res = subprocess.run(
            ["openssl", "passwd", "-6", "-stdin"],
            input=password + "\n",
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0:
            return res.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def read_log_tail(
    path: str = "/var/log/sovr-install.log",
    max_lines: int = 6,
    max_bytes: int = 16384,
) -> list[str]:
    """Lee las últimas líneas limpias del registro, normalizando retornos de carro."""
    read_bytes = max(max_bytes, max_lines * 512)
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - read_bytes))
            raw = fh.read().decode("utf-8", errors="ignore")
    except OSError:
        return []
    cleaned: list[str] = []
    for raw_line in raw.split("\n"):
        if "\r" in raw_line:
            segs = [s.rstrip() for s in raw_line.split("\r") if s.strip()]
            line = segs[-1] if segs else ""
        else:
            line = raw_line.rstrip()
        if line.strip():
            cleaned.append(line)
    return cleaned[-max_lines:]


def parse_step_line(line: str) -> tuple[int, int, int, str] | None:
    """Extrae marcadores @@STEP idx/total pct msg@@ emitidos por sovr-install --apply."""
    m = re.match(r"^@@STEP\s+(\d+)/(\d+)\s+(\d+)\s+(.+?)@@$", line.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)


class Colors:
    HEADER = 1
    SIDEBAR_DONE = 2
    SIDEBAR_CURR = 3
    SIDEBAR_PEND = 4
    SELECTED = 5
    ACCENT = 6
    OK = 7
    WARN = 8
    ERR = 9
    DANGER_BTN = 10
    BAR_FILL = 11


def init_colors() -> None:
    curses.start_color()
    try:
        curses.use_default_colors()
        bg = -1
    except curses.error:
        bg = curses.COLOR_BLACK
    curses.init_pair(Colors.HEADER, curses.COLOR_WHITE, curses.COLOR_BLUE)
    curses.init_pair(Colors.SIDEBAR_DONE, curses.COLOR_GREEN, bg)
    curses.init_pair(Colors.SIDEBAR_CURR, curses.COLOR_CYAN, bg)
    curses.init_pair(Colors.SIDEBAR_PEND, curses.COLOR_WHITE, bg)
    curses.init_pair(Colors.SELECTED, curses.COLOR_WHITE, curses.COLOR_BLUE)
    curses.init_pair(Colors.ACCENT, curses.COLOR_CYAN, bg)
    curses.init_pair(Colors.OK, curses.COLOR_GREEN, bg)
    curses.init_pair(Colors.WARN, curses.COLOR_YELLOW, bg)
    curses.init_pair(Colors.ERR, curses.COLOR_RED, bg)
    curses.init_pair(Colors.DANGER_BTN, curses.COLOR_WHITE, curses.COLOR_RED)
    curses.init_pair(Colors.BAR_FILL, curses.COLOR_BLACK, curses.COLOR_CYAN)


def safe_add(win: curses.window, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x >= w:
        return
    avail = w - max(0, x)
    if x < 0:
        text = text[-x:]
        x = 0
        avail = w
    if avail <= 0:
        return
    try:
        win.addnstr(y, x, text, max(0, avail - 1) if (y == h - 1) else avail, attr)
    except curses.error:
        pass


def draw_chrome(stdscr: curses.window, active_step: int, hw_badge: str, footer: str) -> tuple[int, int, int, int]:
    """Dibuja cabecera, sidebar lateral (si cabe) y barra inferior; devuelve (top, left, height, width)."""
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    title_l = "  SOVR NODE OS 1.1  ·  Instalador Bare Metal OpenZFS"
    badge = f"[UEFI · {hw_badge[:28]}]  "
    hdr = title_l.ljust(max(1, w - len(badge))) + badge
    safe_add(stdscr, 0, 0, hdr[:w], curses.color_pair(Colors.HEADER) | curses.A_BOLD)

    safe_add(
        stdscr,
        h - 1,
        0,
        f"  {footer}".ljust(w),
        curses.color_pair(Colors.HEADER),
    )

    content_top = 2
    content_h = max(10, h - 4)
    if w >= 92:
        side_w = 29
        for row in range(1, h - 1):
            safe_add(stdscr, row, side_w, "│", curses.color_pair(Colors.ACCENT) | curses.A_DIM)
        safe_add(stdscr, 2, 2, "PROGRESO", curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
        y = 4
        compact = h < 27
        for idx, (label, sub) in enumerate(STEPS):
            if y >= h - 2:
                break
            if idx < active_step:
                mark, attr = "✓", curses.color_pair(Colors.SIDEBAR_DONE) | curses.A_BOLD
            elif idx == active_step:
                mark, attr = "●", curses.color_pair(Colors.SIDEBAR_CURR) | curses.A_BOLD
            else:
                mark, attr = "○", curses.color_pair(Colors.SIDEBAR_PEND) | curses.A_DIM
            safe_add(stdscr, y, 2, f"{mark} {label[:side_w - 4]}", attr)
            if idx == active_step and y + 1 < h - 2:
                safe_add(stdscr, y + 1, 4, sub[:side_w - 6], curses.color_pair(Colors.SIDEBAR_CURR))
                y += 2 if compact else 3
            else:
                y += 1 if compact else 2
        content_left = side_w + 3
        content_w = max(36, w - content_left - 2)
    else:
        content_left = 2
        content_w = max(36, w - 4)
        step_hdr = f"Paso {active_step + 1}/{len(STEPS)}: {STEPS[active_step][0]}"
        safe_add(stdscr, 1, 2, step_hdr, curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
        content_top = 3
        content_h = max(10, h - 5)

    return content_top, content_left, content_h, content_w


class InstallerApp:
    def __init__(self, stdscr: curses.window, apply_cmd: str) -> None:
        self.stdscr = stdscr
        self.apply_cmd = apply_cmd
        self.is_vbox, vbox_badge = detect_virtualbox()
        self.is_vmware, vmw_badge = detect_vmware()
        self.hw_badge = vmw_badge if self.is_vmware else vbox_badge
        self.net_iface, self.net_cur_cidr, self.net_cur_gw = detect_active_network()
        self.disks = list_target_disks()

        self.cfg: dict[str, Any] = {
            "locale": "es_ES.UTF-8",
            "keymap": "es",
            "timezone": "Europe/Madrid",
            "net_mode": "dhcp",
            "net_iface": self.net_iface,
            "net_cidr": self.net_cur_cidr or "192.168.1.50/24",
            "net_gw": self.net_cur_gw or "192.168.1.1",
            "net_dns": "1.1.1.1 8.8.8.8",
            "topology": "single",
            "disks": [self.disks[0]["path"]] if self.disks else [],
            "encrypt_zfs": False,
            "zfs_passphrase": "",
            "zfs_passphrase2": "",
            "hostname": "sovr-node",
            "admin_user": "sovr",
            "password": "",
            "password2": "",
            "password_hash": "",
            "ssh_authorized_keys": [],
            "purpose": "none",
            "catalog": [],
            "extra_modules": [],
            "apt_packages": [],
            "nft_ports": [],
            "enable_services": [],
            "install_vbox_guest": self.is_vbox,
            "install_vmware_guest": self.is_vmware,
            "install_ui": False,
        }

    def sync_install_plan(self) -> dict[str, list[str]]:
        """Sincroniza módulos, paquetes online, puertos y servicios según propósito y catálogo."""
        extra_mods = [m for m in self.cfg.get("extra_modules", []) if m != "ui"]
        if self.cfg.get("install_ui"):
            extra_mods.append("ui")
        plan = sovr_catalog.resolve_install_plan(
            purpose=self.cfg.get("purpose", "none"),
            catalog_ids=self.cfg.get("catalog", []),
            extra_modules=extra_mods,
            extra_apt=[],
        )
        self.cfg["extra_modules"] = plan["modules"]
        self.cfg["apt_packages"] = plan["apt_packages"]
        self.cfg["nft_ports"] = plan["nft_ports"]
        self.cfg["enable_services"] = plan["enable_services"]
        if "ui" in plan["modules"]:
            self.cfg["install_ui"] = True
        return plan

    def animate_step_range(
        self,
        render_fn: Callable[[int], None],
        start_n: int,
        end_n: int,
        frame_ms: int = 16,
    ) -> None:
        """Anima suavemente transiciones de filas con interrupción inmediata ante tecla."""
        if os.environ.get("SOVR_TUI_NO_ANIM") == "1" or start_n == end_n:
            render_fn(end_n)
            return
        step = 1 if end_n > start_n else -1
        self.stdscr.nodelay(True)
        try:
            cur = start_n
            while cur != end_n:
                cur += step
                render_fn(cur)
                self.stdscr.refresh()
                ch = self.stdscr.getch()
                if ch != -1:
                    curses.ungetch(ch)
                    render_fn(end_n)
                    return
                time.sleep(frame_ms / 1000.0)
        finally:
            self.stdscr.nodelay(False)

    def run(self) -> int:
        init_colors()
        curses.curs_set(0)
        self.stdscr.keypad(True)

        handlers: list[Callable[[], int]] = [
            self.step_welcome,
            self.step_locale,
            self.step_network,
            self.step_storage,
            self.step_identity,
            self.step_purpose,
            self.step_catalog_and_hw,
            self.step_summary,
        ]
        idx = 0
        while 0 <= idx < len(handlers):
            rc = handlers[idx]()
            if rc == 1:
                idx += 1
            elif rc == 2:
                idx = 7
            elif rc == -1:
                idx = max(0, idx - 1)
            elif rc == 99:
                return 0
        if idx == len(handlers):
            return self.step_install()
        return 0

    def draw_section_title(self, top: int, left: int, width: int, title: str, subtitle: str) -> int:
        safe_add(self.stdscr, top, left, title, curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
        safe_add(self.stdscr, top + 1, left, subtitle, curses.A_DIM)
        safe_add(self.stdscr, top + 2, left, "─" * min(width, 64), curses.color_pair(Colors.ACCENT) | curses.A_DIM)
        return top + 4

    def step_welcome(self) -> int:
        btn = 0
        while True:
            top, left, _, width = draw_chrome(self.stdscr, 0, self.hw_badge, "[←/→/Tab] Elegir botón   [Enter] Confirmar   [Q] Salir")
            y = self.draw_section_title(
                top, left, width,
                "Bienvenido a SOVR Node OS 1.2",
                "Servidor soberano bare metal · Debian 13 (trixie) + OpenZFS A/B",
            )
            bullets = [
                ("• Soberanía local:", "sin telemetría, sin cuentas en la nube ni rastreadores."),
                ("• Entornos A/B OpenZFS:", "zroot/ROOT/sovr-A y sovr-B aislados de zroot/DATA."),
                ("• Arranque UEFI directo:", "ZFSBootMenu dual con snapshot base automático."),
                ("• Perfiles y YAML:", "base mínima offline, roles online o piloto automático."),
                ("• Licencias libres:", "Debian 13 · OpenZFS (CDDL) · ZFSBootMenu (MIT) ·"),
                ("", "Podman (Apache 2.0) · Cockpit (LGPL 2.1) · Plymouth (GPLv2)."),
            ]
            for bold_p, rest in bullets:
                if bold_p:
                    safe_add(self.stdscr, y, left, bold_p, curses.A_BOLD)
                    safe_add(self.stdscr, y, left + len(bold_p) + 1, rest)
                else:
                    safe_add(self.stdscr, y, left + 2, rest)
                y += 1

            y += 1
            safe_add(
                self.stdscr,
                y,
                left,
                "AVISO: Este asistente particionará y formateará por completo el/los disco(s) elegidos.",
                curses.color_pair(Colors.WARN) | curses.A_BOLD,
            )
            y += 2
            a1 = curses.color_pair(Colors.SELECTED if btn == 0 else Colors.ACCENT) | curses.A_BOLD
            a2 = curses.color_pair(Colors.SELECTED if btn == 1 else Colors.SIDEBAR_PEND) | curses.A_BOLD
            safe_add(self.stdscr, y, left, " [ Aceptar y continuar ] ", a1)
            safe_add(self.stdscr, y, left + 27, " [ Cancelar ] ", a2)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_LEFT, curses.KEY_RIGHT, 9):
                btn = 1 - btn
            elif ch in (10, 13, curses.KEY_ENTER):
                return 1 if btn == 0 else 99
            elif ch in (ord("q"), ord("Q"), 27):
                return 99

    def step_locale(self) -> int:
        row = 0
        opts = [LOCALE_OPTS, KEYMAP_OPTS, TZ_OPTS]
        keys = ["locale", "keymap", "timezone"]
        labels = ["Idioma del sistema", "Distribución de teclado", "Zona horaria"]
        while True:
            top, left, _, width = draw_chrome(self.stdscr, 1, self.hw_badge, "[↑/↓] Campo   [←/→/Espacio] Cambiar opción   [Enter] Siguiente   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Idioma, Teclado y Zona Horaria", "Configuración regional del sistema instalado")

            for i in range(3):
                cur_val = self.cfg[keys[i]]
                cur_desc = next((d for v, d in opts[i] if v == cur_val), cur_val)
                sel = row == i
                prefix = "▶ " if sel else "  "
                attr = curses.color_pair(Colors.SELECTED if sel else Colors.SIDEBAR_PEND) | (curses.A_BOLD if sel else 0)
                safe_add(self.stdscr, y, left, f"{prefix}{labels[i]:<24}:  < {cur_val} · {cur_desc} >", attr)
                y += 2

            safe_add(self.stdscr, y + 1, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == 3 else Colors.ACCENT) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % 4
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % 4
            elif ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord(" ")) and row < 3:
                vals = [v for v, _ in opts[row]]
                idx = vals.index(self.cfg[keys[row]]) if self.cfg[keys[row]] in vals else 0
                step = -1 if ch == curses.KEY_LEFT else 1
                self.cfg[keys[row]] = vals[(idx + step) % len(vals)]
            elif ch in (10, 13, curses.KEY_ENTER):
                if row < 3:
                    row += 1
                else:
                    return 1
            elif ch == 27:
                return -1

    def edit_inline(self, y: int, x: int, width: int, val: str, secret: bool = False) -> str:
        curses.curs_set(1)
        buf = list(val)
        pos = len(buf)
        while True:
            shown = ("*" * len(buf)) if secret else "".join(buf)
            view = shown[max(0, pos - width + 2) :]
            safe_add(self.stdscr, y, x, view.ljust(width)[:width], curses.color_pair(Colors.SELECTED))
            self.stdscr.move(y, min(x + width - 1, x + min(pos, len(view))))
            self.stdscr.refresh()
            ch = self.stdscr.getch()
            if ch in (10, 13, curses.KEY_ENTER, 27, 9):
                curses.curs_set(0)
                return "".join(buf) if ch != 27 else val
            elif ch in (curses.KEY_BACKSPACE, 127, 8):
                if pos > 0:
                    del buf[pos - 1]
                    pos -= 1
            elif ch == curses.KEY_DC:
                if pos < len(buf):
                    del buf[pos]
            elif ch == curses.KEY_LEFT:
                pos = max(0, pos - 1)
            elif ch == curses.KEY_RIGHT:
                pos = min(len(buf), pos + 1)
            elif 32 <= ch <= 126:
                buf.insert(pos, chr(ch))
                pos += 1

    def step_network(self) -> int:
        row = 0
        err_msg = ""
        while True:
            is_static = self.cfg["net_mode"] == "static"
            max_row = 5 if is_static else 1
            row = min(row, max_row)
            top, left, _, width = draw_chrome(self.stdscr, 2, self.hw_badge, "[↑/↓] Campo   [Espacio/Enter] Editar o cambiar   [Esc] Atrás")
            y = self.draw_section_title(
                top, left, width,
                "Configuración de Red",
                f"Detectado ahora: {self.net_iface} ({self.net_cur_cidr or 'sin IPv4'} · GW {self.net_cur_gw or '-'})",
            )
            mode_lbl = "IP Estática manual" if is_static else "DHCP automático (recomendado para router/VM)"
            safe_add(
                self.stdscr, y, left,
                f"{'▶ ' if row == 0 else '  '}Modo de red             :  < {mode_lbl} >",
                curses.color_pair(Colors.SELECTED if row == 0 else Colors.SIDEBAR_PEND) | (curses.A_BOLD if row == 0 else 0),
            )
            y += 2

            fields = [("net_iface", "Interfaz"), ("net_cidr", "IP / CIDR"), ("net_gw", "Puerta enlace"), ("net_dns", "Servidores DNS")]
            if is_static:
                for i, (key, lbl) in enumerate(fields, start=1):
                    sel = row == i
                    safe_add(
                        self.stdscr, y, left,
                        f"{'▶ ' if sel else '  '}{lbl:<24}:  [{self.cfg[key]:<28}]",
                        curses.color_pair(Colors.SELECTED if sel else Colors.SIDEBAR_PEND) | (curses.A_BOLD if sel else 0),
                    )
                    y += 1
                y += 1

            btn_idx = 5 if is_static else 1
            safe_add(self.stdscr, y, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == btn_idx else Colors.ACCENT) | curses.A_BOLD)
            if err_msg:
                safe_add(self.stdscr, y + 2, left, f"Error: {err_msg}", curses.color_pair(Colors.ERR) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % (max_row + 1)
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % (max_row + 1)
            elif ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord(" ")) and row == 0:
                self.cfg["net_mode"] = "dhcp" if is_static else "static"
                err_msg = ""
            elif ch in (10, 13, curses.KEY_ENTER):
                if row == 0:
                    row = 1
                elif is_static and 1 <= row <= 4:
                    k = fields[row - 1][0]
                    field_y = top + 6 + (row - 1)
                    self.cfg[k] = self.edit_inline(field_y, left + 29, 28, self.cfg[k]).strip()
                    err_msg = ""
                    row += 1
                else:
                    if is_static:
                        err_msg = (
                            ("" if self.cfg["net_iface"] else "Indica la interfaz de red.")
                            or validate_cidr(self.cfg["net_cidr"])
                            or validate_ipv4(self.cfg["net_gw"])
                            or validate_dns_list(self.cfg["net_dns"])
                            or ""
                        )
                    if not err_msg:
                        return 1
            elif ch == 27:
                return -1

    def step_storage(self) -> int:
        row = 0
        err_msg = ""
        while True:
            self.disks = self.disks or list_target_disks()
            top, left, _, width = draw_chrome(self.stdscr, 3, self.hw_badge, "[↑/↓] Mover   [Espacio] Elegir/Cifrar   [Enter] Editar/Siguiente   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Almacenamiento OpenZFS", "Pool zroot con entornos A/B (zstd, ashift=12, autotrim=on)")

            topo_txt = "1 disco (single)" if self.cfg["topology"] == "single" else "2 discos en Mirror RAID-1 (redundancia)"
            safe_add(
                self.stdscr, y, left,
                f"{'▶ ' if row == 0 else '  '}Topología ZFS           :  < {topo_txt} >",
                curses.color_pair(Colors.SELECTED if row == 0 else Colors.SIDEBAR_PEND) | (curses.A_BOLD if row == 0 else 0),
            )
            y += 2

            if not self.disks:
                safe_add(self.stdscr, y, left, "No se detectaron discos de destino (excluyendo el medio Live).", curses.color_pair(Colors.ERR) | curses.A_BOLD)
                y += 2
            else:
                for i, d in enumerate(self.disks, start=1):
                    checked = d["path"] in self.cfg["disks"]
                    sel = row == i
                    mark = "[x]" if checked else "[ ]"
                    line = f"{'▶ ' if sel else '  '}{mark} {d['path']:<12} {d['size']:<8} {d['model']} ({d['tran']})"
                    safe_add(
                        self.stdscr, y, left, line,
                        curses.color_pair(Colors.SELECTED if sel else (Colors.OK if checked else Colors.SIDEBAR_PEND)) | (curses.A_BOLD if sel or checked else 0),
                    )
                    y += 1
                y += 1

            enc_idx = len(self.disks) + 1
            enc_on = bool(self.cfg.get("encrypt_zfs"))
            enc_mk = "[x]" if enc_on else "[ ]"
            sel_enc = row == enc_idx
            safe_add(
                self.stdscr, y, left,
                f"{'▶ ' if sel_enc else '  '}{enc_mk} Cifrado nativo OpenZFS (AES-256-GCM · PBKDF2 500k)",
                curses.color_pair(Colors.SELECTED if sel_enc else (Colors.OK if enc_on else Colors.SIDEBAR_PEND)) | (curses.A_BOLD if sel_enc or enc_on else 0),
            )
            y += 1

            pw1_y = pw2_y = -1
            if enc_on:
                pw1_idx = enc_idx + 1
                pw2_idx = enc_idx + 2
                btn_idx = enc_idx + 3
                p1_show = "*" * len(self.cfg["zfs_passphrase"])
                p2_show = "*" * len(self.cfg["zfs_passphrase2"])
                pw1_y = y + 1
                pw2_y = y + 2
                safe_add(
                    self.stdscr, pw1_y, left,
                    f"{'▶ ' if row == pw1_idx else '  '}  Frase de paso ZFS   :  [{p1_show:<26}]",
                    curses.color_pair(Colors.SELECTED if row == pw1_idx else Colors.SIDEBAR_PEND) | (curses.A_BOLD if row == pw1_idx else 0),
                )
                safe_add(
                    self.stdscr, pw2_y, left,
                    f"{'▶ ' if row == pw2_idx else '  '}  Repite frase ZFS      :  [{p2_show:<26}]",
                    curses.color_pair(Colors.SELECTED if row == pw2_idx else Colors.SIDEBAR_PEND) | (curses.A_BOLD if row == pw2_idx else 0),
                )
                y += 4
            else:
                pw1_idx = pw2_idx = -1
                btn_idx = enc_idx + 1
                y += 1

            row = min(row, btn_idx)
            safe_add(self.stdscr, y, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == btn_idx else Colors.ACCENT) | curses.A_BOLD)
            if err_msg:
                safe_add(self.stdscr, y + 2, left, f"Error: {err_msg}", curses.color_pair(Colors.ERR) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % (btn_idx + 1)
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % (btn_idx + 1)
            elif ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord(" ")) and row == 0:
                self.cfg["topology"] = "mirror" if self.cfg["topology"] == "single" else "single"
                if self.cfg["topology"] == "single" and len(self.cfg["disks"]) > 1:
                    self.cfg["disks"] = self.cfg["disks"][:1]
                err_msg = ""
            elif ch == ord(" ") and 1 <= row <= len(self.disks):
                dpath = self.disks[row - 1]["path"]
                if self.cfg["topology"] == "single":
                    self.cfg["disks"] = [dpath]
                else:
                    if dpath in self.cfg["disks"]:
                        self.cfg["disks"].remove(dpath)
                    elif len(self.cfg["disks"]) < 2:
                        self.cfg["disks"].append(dpath)
                err_msg = ""
            elif ch in (ord(" "), 10, 13, curses.KEY_ENTER) and row == enc_idx:
                self.cfg["encrypt_zfs"] = not enc_on
                if not self.cfg["encrypt_zfs"]:
                    self.cfg["zfs_passphrase"] = ""
                    self.cfg["zfs_passphrase2"] = ""
                elif ch in (10, 13, curses.KEY_ENTER):
                    row = enc_idx + 1
                err_msg = ""
            elif ch in (10, 13, curses.KEY_ENTER):
                if enc_on and row == pw1_idx:
                    self.cfg["zfs_passphrase"] = self.edit_inline(pw1_y, left + 29, 26, self.cfg["zfs_passphrase"], secret=True)
                    err_msg = ""
                    row = pw2_idx
                elif enc_on and row == pw2_idx:
                    self.cfg["zfs_passphrase2"] = self.edit_inline(pw2_y, left + 29, 26, self.cfg["zfs_passphrase2"], secret=True)
                    err_msg = ""
                    row = btn_idx
                elif row < enc_idx and self.disks:
                    if row >= 1 and self.disks[row - 1]["path"] not in self.cfg["disks"]:
                        dpath = self.disks[row - 1]["path"]
                        self.cfg["disks"] = [dpath] if self.cfg["topology"] == "single" else (self.cfg["disks"] + [dpath])[:2]
                    row = btn_idx
                else:
                    need = 2 if self.cfg["topology"] == "mirror" else 1
                    if len(self.cfg["disks"]) != need:
                        err_msg = f"Selecciona exactamente {need} disco(s) para topología '{self.cfg['topology']}'."
                    elif enc_on and len(self.cfg["zfs_passphrase"]) < 8:
                        err_msg = "La frase de paso ZFS requiere mínimo 8 caracteres."
                    elif enc_on and self.cfg["zfs_passphrase"] != self.cfg["zfs_passphrase2"]:
                        err_msg = "Las frases de paso ZFS no coinciden."
                    else:
                        return 1
            elif ch == 27:
                return -1

    def step_identity(self) -> int:
        row = 0
        err_msg = ""
        fields = [
            ("hostname", "Hostname servidor", False),
            ("admin_user", "Usuario sudo", False),
            ("password", "Contraseña", True),
            ("password2", "Repite contraseña", True),
        ]
        while True:
            top, left, _, width = draw_chrome(self.stdscr, 4, self.hw_badge, "[↑/↓] Campo   [Enter] Editar / Continuar   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Identidad y Cuenta Administrador", "root queda bloqueado; administración vía sudo y Cockpit")

            for i, (key, lbl, secret) in enumerate(fields):
                sel = row == i
                shown = ("*" * len(self.cfg[key])) if secret else self.cfg[key]
                safe_add(
                    self.stdscr, y, left,
                    f"{'▶ ' if sel else '  '}{lbl:<22}:  [{shown:<28}]",
                    curses.color_pair(Colors.SELECTED if sel else Colors.SIDEBAR_PEND) | (curses.A_BOLD if sel else 0),
                )
                y += 2

            safe_add(self.stdscr, y, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == 4 else Colors.ACCENT) | curses.A_BOLD)
            if err_msg:
                safe_add(self.stdscr, y + 2, left, f"Error: {err_msg}", curses.color_pair(Colors.ERR) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % 5
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % 5
            elif ch in (10, 13, curses.KEY_ENTER):
                if row < 4:
                    k, _, secret = fields[row]
                    fy = top + 4 + row * 2
                    val = self.edit_inline(fy, left + 27, 28, self.cfg[k], secret=secret)
                    self.cfg[k] = val if secret else val.strip()
                    err_msg = ""
                    row += 1
                else:
                    err_msg = (
                        validate_hostname(self.cfg["hostname"])
                        or validate_username(self.cfg["admin_user"])
                        or ("La contraseña no puede estar vacía." if not self.cfg["password"] and not self.cfg["password_hash"] else "")
                        or ("Las contraseñas no coinciden." if self.cfg["password"] != self.cfg["password2"] else "")
                    )
                    if not err_msg:
                        return 1
            elif ch == 27:
                return -1

    def step_purpose(self) -> int:
        purposes = sovr_catalog.SERVER_PURPOSES
        cur_id = self.cfg.get("purpose", "none")
        row = next((i for i, p in enumerate(purposes) if p["id"] == cur_id), 0)
        scroll = 0
        err_msg = ""
        yaml_src = "/tmp/sovr-autoinstall.yaml"
        kvm_ok = sovr_catalog.has_kvm_virt()

        def draw_purpose_screen(detail_lines: int = 3) -> int:
            nonlocal scroll
            top, left, ch_h, width = draw_chrome(
                self.stdscr, 5, self.hw_badge,
                "[↑/↓] Propósito   [Espacio] Marcar   [Enter] Elegir / YAML   [Esc] Atrás",
            )
            y = self.draw_section_title(
                top, left, width,
                "¿Cuál será el propósito de este servidor?",
                "Paquetes siempre en última versión online vía APT o piloto automático YAML",
            )
            reserved_bottom = detail_lines + 4
            list_h = max(4, ch_h - (y - top) - reserved_bottom)
            if row < scroll:
                scroll = row
            elif row >= scroll + list_h:
                scroll = row - list_h + 1

            for vis_i in range(list_h):
                p_idx = scroll + vis_i
                if p_idx >= len(purposes):
                    break
                p = purposes[p_idx]
                hovered = p_idx == row
                chosen = p["id"] == self.cfg.get("purpose")
                mark = "(*)" if chosen else "( )"
                prefix = "▶ " if hovered else "  "
                attr = curses.color_pair(Colors.SELECTED if hovered else (Colors.OK if chosen else Colors.SIDEBAR_PEND))
                if hovered or chosen:
                    attr |= curses.A_BOLD
                safe_add(self.stdscr, y + vis_i, left, f"{prefix}{mark} {p['label']}"[: width - 2], attr)

            box_y = y + min(list_h, len(purposes)) + 1
            hp = purposes[min(row, len(purposes) - 1)]
            plan = sovr_catalog.resolve_install_plan(
                hp["id"],
                self.cfg["catalog"] if hp["id"] == "custom" else [],
            )
            pkgs_txt = ", ".join(plan["apt_packages"]) or "ninguno (100 % offline base)"
            mods_txt = ", ".join(plan["modules"]) or "base"
            ports_txt = ", ".join(plan["nft_ports"]) or "solo 22/tcp, 9090/tcp, 5353/udp"

            details = [
                f"Descripción : {hp['desc']}",
                f"APT online  : {pkgs_txt}  |  Módulos: {mods_txt}",
                f"Firewall    : {ports_txt}",
            ]
            if hp.get("requires_kvm") and not kvm_ok:
                details[2] = "AVISO CPU   : Sin VMX/SVM detectado en este equipo; KVM funcionará sin aceleración HW."

            safe_add(self.stdscr, box_y, left, "─" * min(width - 2, 64), curses.color_pair(Colors.ACCENT) | curses.A_DIM)
            for di in range(min(detail_lines, len(details))):
                color = curses.color_pair(Colors.WARN) if details[di].startswith("AVISO") else curses.A_DIM
                safe_add(self.stdscr, box_y + 1 + di, left, details[di][: width - 2], color)

            if err_msg:
                safe_add(self.stdscr, box_y + 1 + detail_lines, left, f"Error: {err_msg}"[: width - 2], curses.color_pair(Colors.ERR) | curses.A_BOLD)
            return box_y + 1 + detail_lines

        while True:
            msg_y = draw_purpose_screen(3)
            self.stdscr.refresh()
            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                old_row = row
                row = (row - 1) % len(purposes)
                err_msg = ""
                if row != old_row:
                    self.animate_step_range(draw_purpose_screen, 1, 3, frame_ms=14)
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                old_row = row
                row = (row + 1) % len(purposes)
                err_msg = ""
                if row != old_row:
                    self.animate_step_range(draw_purpose_screen, 1, 3, frame_ms=14)
            elif ch == ord(" "):
                if purposes[row]["id"] != "autoinstall":
                    self.cfg["purpose"] = purposes[row]["id"]
                    err_msg = ""
            elif ch in (10, 13, curses.KEY_ENTER):
                chosen_p = purposes[row]
                if chosen_p["id"] == "autoinstall":
                    safe_add(self.stdscr, msg_y, 32 if self.stdscr.getmaxyx()[1] >= 92 else 2, "YAML ruta/URL:", curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
                    base_x = (32 if self.stdscr.getmaxyx()[1] >= 92 else 2) + 15
                    entered = self.edit_inline(msg_y, base_x, 38, yaml_src).strip()
                    if not entered:
                        continue
                    yaml_src = entered
                    try:
                        raw_yaml = sovr_catalog.load_autoinstall_yaml(yaml_src)
                        norm = sovr_catalog.normalize_autoinstall_cfg(
                            raw_yaml,
                            available_disks=self.disks or list_target_disks(),
                            is_vbox=self.is_vbox,
                            default_iface=self.net_iface,
                        )
                        self.cfg.update(norm)
                        self.cfg["password2"] = norm.get("password", "")
                        return 2
                    except Exception as exc:
                        err_msg = str(exc)
                else:
                    self.cfg["purpose"] = chosen_p["id"]
                    self.sync_install_plan()
                    return 1
            elif ch == 27:
                return -1

    def step_catalog_and_hw(self) -> int:
        is_custom = self.cfg.get("purpose") == "custom"

        if not is_custom:
            row = 0
            while True:
                plan = self.sync_install_plan()
                top, left, _, width = draw_chrome(
                    self.stdscr, 6, self.hw_badge,
                    "[↑/↓] Mover   [Espacio] Activar/Desactivar   [Enter] Siguiente   [Esc] Atrás",
                )
                y = self.draw_section_title(
                    top, left, width,
                    "Hardware y Opciones Adicionales",
                    f"Perfil activo: {sovr_catalog.get_purpose(self.cfg['purpose'])['short']}",
                )
                vb_mark = "[x]" if self.cfg["install_vbox_guest"] else "[ ]"
                vm_mark = "[x]" if self.cfg["install_vmware_guest"] else "[ ]"
                ui_mark = "[x]" if self.cfg["install_ui"] else "[ ]"
                vb_note = (
                    f"Detectado {self.hw_badge} (recomendado; requiere red o CD)"
                    if self.is_vbox
                    else f"Hardware '{self.hw_badge}': no necesario en bare metal"
                )
                vm_note = (
                    f"Detectado {self.hw_badge} (open-vm-tools; recomendado)"
                    if self.is_vmware
                    else "Opcional para VMware Fusion / Workstation / ESXi"
                )
                safe_add(
                    self.stdscr, y, left,
                    f"{'▶ ' if row == 0 else '  '}{vb_mark} Instalar VirtualBox Guest Additions",
                    curses.color_pair(Colors.SELECTED if row == 0 else (Colors.OK if self.cfg["install_vbox_guest"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD,
                )
                safe_add(self.stdscr, y + 1, left + 6, vb_note[: width - 8], curses.color_pair(Colors.OK if self.is_vbox else Colors.SIDEBAR_PEND) | curses.A_DIM)

                safe_add(
                    self.stdscr, y + 2, left,
                    f"{'▶ ' if row == 1 else '  '}{vm_mark} Instalar VMware Tools (open-vm-tools)",
                    curses.color_pair(Colors.SELECTED if row == 1 else (Colors.OK if self.cfg["install_vmware_guest"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD,
                )
                safe_add(self.stdscr, y + 3, left + 6, vm_note[: width - 8], curses.color_pair(Colors.OK if self.is_vmware else Colors.SIDEBAR_PEND) | curses.A_DIM)

                safe_add(
                    self.stdscr, y + 4, left,
                    f"{'▶ ' if row == 2 else '  '}{ui_mark} Instalar módulo gráfico local 'sovr ui' (cage + WebKitGTK 6.0)",
                    curses.color_pair(Colors.SELECTED if row == 2 else (Colors.OK if self.cfg["install_ui"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD,
                )
                safe_add(self.stdscr, y + 5, left + 6, "Opcional; visor Wayland ligero (~150 MiB RAM), instalable luego con 'sovr modules install ui'", curses.A_DIM)

                y_prev = y + 7
                safe_add(self.stdscr, y_prev, left, "Vista previa de despliegue online:", curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
                safe_add(self.stdscr, y_prev + 1, left + 2, f"• Paquetes APT : {', '.join(plan['apt_packages']) or 'ninguno (100 % offline)'}"[: width - 4], curses.A_DIM)
                safe_add(self.stdscr, y_prev + 2, left + 2, f"• Puertos red  : {', '.join(plan['nft_ports']) or 'solo base (22, 9090, 5353)'}"[: width - 4], curses.A_DIM)

                safe_add(self.stdscr, y_prev + 4, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == 3 else Colors.ACCENT) | curses.A_BOLD)
                self.stdscr.refresh()

                ch = self.stdscr.getch()
                if ch in (curses.KEY_UP, ord("k")):
                    row = (row - 1) % 4
                elif ch in (curses.KEY_DOWN, ord("j"), 9):
                    row = (row + 1) % 4
                elif ch == ord(" "):
                    if row == 0:
                        self.cfg["install_vbox_guest"] = not self.cfg["install_vbox_guest"]
                    elif row == 1:
                        self.cfg["install_vmware_guest"] = not self.cfg["install_vmware_guest"]
                    elif row == 2:
                        self.cfg["install_ui"] = not self.cfg["install_ui"]
                        if self.cfg["install_ui"] and "ui_local" not in self.cfg["catalog"]:
                            self.cfg["catalog"].append("ui_local")
                        elif not self.cfg["install_ui"] and "ui_local" in self.cfg["catalog"]:
                            self.cfg["catalog"].remove("ui_local")
                elif ch in (10, 13, curses.KEY_ENTER):
                    if row < 3:
                        row += 1
                    else:
                        self.sync_install_plan()
                        return 1
                elif ch == 27:
                    return -1

        expanded: set[str] = {"ui_mgmt"}
        vis_counts: dict[str, int] = {
            c["id"]: (len(c["items"]) if c["id"] in expanded else 0)
            for c in sovr_catalog.CATALOG_CATEGORIES
        }
        row = 0
        scroll = 0

        def build_rows(override_cat: str | None = None, override_count: int = 0) -> list[dict[str, Any]]:
            rows: list[dict[str, Any]] = [{"kind": "vbox", "id": "vbox"}]
            for cat in sovr_catalog.CATALOG_CATEGORIES:
                cid = cat["id"]
                is_open = cid in expanded
                count = override_count if cid == override_cat else vis_counts[cid]
                rows.append({"kind": "cat", "cat": cat, "open": is_open})
                for item in cat["items"][:count]:
                    rows.append({"kind": "item", "item": item, "cat_id": cid})
            rows.append({"kind": "continue", "id": "continue"})
            return rows

        def draw_custom(rows: list[dict[str, Any]]) -> None:
            nonlocal scroll
            top, left, ch_h, width = draw_chrome(
                self.stdscr, 6, self.hw_badge,
                "[↑/↓] Mover   [→/←/Enter] Desplegar/Plegar   [Espacio] Marcar   [Esc] Atrás",
            )
            plan = self.sync_install_plan()
            y = self.draw_section_title(
                top, left, width,
                "Catálogo Modular Online (Acordeón)",
                f"Seleccionados: {len(self.cfg['catalog'])} elementos  ·  {len(plan['apt_packages'])} paquetes APT + {len(plan['modules'])} módulos",
            )
            view_h = max(6, ch_h - (y - top) - 2)
            if row < scroll:
                scroll = row
            elif row >= scroll + view_h:
                scroll = row - view_h + 1

            for vi in range(view_h):
                ri = scroll + vi
                if ri >= len(rows):
                    break
                entry = rows[ri]
                sel = ri == row
                prefix = "▶ " if sel else "  "
                if entry["kind"] == "vbox":
                    mk = "[x]" if self.cfg["install_vbox_guest"] else "[ ]"
                    attr = curses.color_pair(Colors.SELECTED if sel else (Colors.OK if self.cfg["install_vbox_guest"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD
                    safe_add(self.stdscr, y + vi, left, f"{prefix}{mk} VirtualBox Guest Additions ({self.hw_badge})"[: width - 2], attr)
                elif entry["kind"] == "cat":
                    cat = entry["cat"]
                    arrow = "▾" if entry["open"] else "▸"
                    cnt_sel = sum(1 for it in cat["items"] if it["id"] in self.cfg["catalog"])
                    suffix = f" ({cnt_sel}/{len(cat['items'])})"
                    attr = curses.color_pair(Colors.SELECTED if sel else Colors.ACCENT) | curses.A_BOLD
                    safe_add(self.stdscr, y + vi, left, f"{prefix}{arrow} {cat['label']}{suffix}"[: width - 2], attr)
                elif entry["kind"] == "item":
                    it = entry["item"]
                    checked = it["id"] in self.cfg["catalog"]
                    mk = "[x]" if checked else "[ ]"
                    attr = curses.color_pair(Colors.SELECTED if sel else (Colors.OK if checked else Colors.SIDEBAR_PEND))
                    if sel or checked:
                        attr |= curses.A_BOLD
                    safe_add(self.stdscr, y + vi, left, f"{prefix}   {mk} {it['label']}"[: width - 2], attr)
                else:
                    attr = curses.color_pair(Colors.SELECTED if sel else Colors.ACCENT) | curses.A_BOLD
                    safe_add(self.stdscr, y + vi, left, " [ Continuar ] ", attr)

        while True:
            rows = build_rows()
            row = min(row, len(rows) - 1)
            draw_custom(rows)
            self.stdscr.refresh()
            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % len(rows)
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % len(rows)
            elif ch == 27:
                return -1
            else:
                cur = rows[row]
                if cur["kind"] == "cat" and ch in (curses.KEY_RIGHT, curses.KEY_LEFT, ord(" "), 10, 13, curses.KEY_ENTER):
                    cat = cur["cat"]
                    cid = cat["id"]
                    total_it = len(cat["items"])
                    want_open = (cid not in expanded) if ch in (ord(" "), 10, 13, curses.KEY_ENTER) else (ch == curses.KEY_RIGHT)
                    if want_open and cid not in expanded:
                        expanded.add(cid)
                        self.animate_step_range(
                            lambda n, _c=cid: draw_custom(build_rows(_c, n)),
                            0, total_it, frame_ms=18,
                        )
                        vis_counts[cid] = total_it
                    elif not want_open and cid in expanded:
                        self.animate_step_range(
                            lambda n, _c=cid: draw_custom(build_rows(_c, n)),
                            total_it, 0, frame_ms=18,
                        )
                        expanded.discard(cid)
                        vis_counts[cid] = 0
                elif cur["kind"] == "item" and ch in (ord(" "), 10, 13, curses.KEY_ENTER):
                    iid = cur["item"]["id"]
                    if iid in self.cfg["catalog"]:
                        self.cfg["catalog"].remove(iid)
                    else:
                        self.cfg["catalog"].append(iid)
                    self.cfg["install_ui"] = "ui_local" in self.cfg["catalog"]
                elif cur["kind"] == "vbox" and ch in (ord(" "), 10, 13, curses.KEY_ENTER):
                    self.cfg["install_vbox_guest"] = not self.cfg["install_vbox_guest"]
                elif cur["kind"] == "continue" and ch in (10, 13, curses.KEY_ENTER):
                    self.sync_install_plan()
                    return 1

    def step_summary(self) -> int:
        btn = 1  # por seguridad inicia en [ Atrás ]
        export_msg = ""
        while True:
            plan = self.sync_install_plan()
            top, left, _, width = draw_chrome(self.stdscr, 7, self.hw_badge, "[←/→/Tab] Botón   [Enter] Confirmar   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Confirmación Final Destructiva", "Revisa todos los datos antes de borrar e instalar")

            net_str = "DHCP automático" if self.cfg["net_mode"] == "dhcp" else f"Estática {self.cfg['net_cidr']} ({self.cfg['net_iface']}, GW {self.cfg['net_gw']})"
            p_short = sovr_catalog.get_purpose(self.cfg["purpose"])["short"]
            pkgs_str = ", ".join(plan["apt_packages"]) or "Ninguno (100 % offline)"
            ports_str = ", ".join(plan["nft_ports"]) or "Solo base (22/tcp, 9090/tcp, 5353/udp)"
            ssh_n = len(self.cfg.get("ssh_authorized_keys", []))
            user_str = f"{self.cfg['admin_user']} (sudo; root bloqueado" + (f"; {ssh_n} clave(s) SSH)" if ssh_n else ")")

            rows = [
                ("Topología ZFS", f"{self.cfg['topology']}  →  {', '.join(self.cfg['disks'])}"),
                ("Cifrado ZFS", "AES-256-GCM (PBKDF2 500k)" if self.cfg.get("encrypt_zfs") else "Sin cifrado (estándar)"),
                ("Hostname", self.cfg["hostname"]),
                ("Usuario admin", user_str),
                ("Idioma / Teclado", f"{self.cfg['locale']} / {self.cfg['keymap']} ({self.cfg['timezone']})"),
                ("Red", net_str),
                ("Propósito", f"{p_short}  ·  módulos: {', '.join(plan['modules']) or 'base'}"),
                ("Paquetes online", pkgs_str[: max(20, width - 22)]),
                ("Puertos firewall", ports_str),
                ("Guest / UI", f"VBox: {'Sí' if self.cfg['install_vbox_guest'] else 'No'} · VMware: {'Sí' if self.cfg['install_vmware_guest'] else 'No'} · UI: {'Sí' if self.cfg['install_ui'] else 'No'}"),
            ]
            for k, v in rows:
                safe_add(self.stdscr, y, left, f"{k:<18}:", curses.A_DIM)
                safe_add(self.stdscr, y, left + 20, v[: max(10, width - 21)], curses.A_BOLD)
                y += 1

            y += 1
            safe_add(self.stdscr, y, left, "¡ATENCIÓN! Se destruirán todos los datos en los discos seleccionados.", curses.color_pair(Colors.WARN) | curses.A_BOLD)
            y += 2

            b0 = curses.color_pair(Colors.DANGER_BTN if btn == 0 else Colors.ERR) | curses.A_BOLD
            b1 = curses.color_pair(Colors.SELECTED if btn == 1 else Colors.ACCENT) | curses.A_BOLD
            b2 = curses.color_pair(Colors.SELECTED if btn == 2 else Colors.ACCENT) | curses.A_BOLD
            b3 = curses.color_pair(Colors.SELECTED if btn == 3 else Colors.SIDEBAR_PEND)
            safe_add(self.stdscr, y, left, " [ BORRAR DISCO(S) E INSTALAR ] ", b0)
            safe_add(self.stdscr, y, left + 33, " [ Atrás ] ", b1)
            safe_add(self.stdscr, y, left + 45, " [ Exportar YAML ] ", b2)
            safe_add(self.stdscr, y, left + 65, " [ Cancelar ] ", b3)
            if export_msg:
                safe_add(self.stdscr, y + 2, left, export_msg[: width - 2], curses.color_pair(Colors.OK) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch == curses.KEY_LEFT:
                btn = (btn - 1) % 4
            elif ch in (curses.KEY_RIGHT, 9):
                btn = (btn + 1) % 4
            elif ch == 27:
                return -1
            elif ch in (10, 13, curses.KEY_ENTER):
                if btn == 0:
                    return 1
                if btn == 1:
                    return -1
                if btn == 2:
                    export_cfg = {k: v for k, v in self.cfg.items() if k not in ("zfs_passphrase", "zfs_passphrase2")}
                    if not export_cfg.get("password_hash") and export_cfg.get("password"):
                        export_cfg["password_hash"] = hash_password_openssl(export_cfg["password"])
                    out_yaml = "/tmp/sovr-autoinstall.yaml"
                    try:
                        with open(out_yaml, "w", encoding="utf-8") as fh:
                            fh.write(sovr_catalog.dump_autoinstall_yaml(export_cfg))
                        os.chmod(out_yaml, 0o600)
                        export_msg = f"Perfil guardado en {out_yaml} (úsalo con --autoinstall)"
                    except OSError as exc:
                        export_msg = f"Error al exportar YAML: {exc}"
                else:
                    return 99

    def step_install(self) -> int:
        self.sync_install_plan()
        payload = {k: v for k, v in self.cfg.items() if k not in ("password2", "zfs_passphrase2")}
        fd, cfg_path = tempfile.mkstemp(prefix="sovr-install-", suffix=".json", dir="/run" if os.access("/run", os.W_OK) else None)
        os.chmod(cfg_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

        cur_phase = 1
        target_pct = 2
        display_pct = 2
        frame_idx = 0
        status_txt = APPLY_PHASES[0]
        log_lines: list[str] = []

        proc = subprocess.Popen(
            [self.apply_cmd, "--apply", cfg_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )

        os.set_blocking(proc.stdout.fileno(), False)
        while True:
            while proc.stdout:
                chunk = proc.stdout.readline()
                if not chunk:
                    break
                line = chunk.rstrip("\r\n")
                parsed = parse_step_line(line)
                if parsed:
                    cur_phase, _, target_pct, status_txt = parsed
                elif line:
                    log_lines.append(line)

            if display_pct < target_pct:
                display_pct = min(target_pct, display_pct + max(1, (target_pct - display_pct) // 3))
            elif display_pct > target_pct:
                display_pct = target_pct

            top, left, _, width = draw_chrome(self.stdscr, 8, self.hw_badge, "Instalación en curso — no apagues ni desconectes el equipo")
            y = self.draw_section_title(top, left, width, "Desplegando SOVR Node OS 1.2", status_txt)

            bar_w = max(24, width - 10)
            filled = int(bar_w * max(0, min(100, display_pct)) / 100)
            safe_add(self.stdscr, y, left, "[", curses.color_pair(Colors.ACCENT))
            safe_add(self.stdscr, y, left + 1, " " * filled, curses.color_pair(Colors.BAR_FILL))
            safe_add(self.stdscr, y, left + 1 + filled, "·" * (bar_w - filled), curses.A_DIM)
            safe_add(self.stdscr, y, left + 1 + bar_w, f"] {display_pct:3d}%", curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
            y += 2

            spin_ch = BRAILLE_SPINNER[frame_idx % len(BRAILLE_SPINNER)]
            frame_idx += 1
            for i, name in enumerate(APPLY_PHASES, start=1):
                if i < cur_phase or (proc.poll() == 0 and i <= TOTAL_APPLY_PHASES):
                    tag, attr = "[OK]", curses.color_pair(Colors.OK) | curses.A_BOLD
                elif i == cur_phase:
                    tag, attr = f"[ {spin_ch}]", curses.color_pair(Colors.ACCENT) | curses.A_BOLD
                else:
                    tag, attr = "[  ]", curses.A_DIM
                safe_add(self.stdscr, y, left, f"{tag} [{i}/{TOTAL_APPLY_PHASES}] {name}"[: width - 2], attr)
                y += 1

            h, _w = self.stdscr.getmaxyx()
            box_top = y + 1
            box_bottom = h - 2
            box_w = max(26, width)
            inner_h = max(3, box_bottom - box_top - 1)
            inner_w = max(20, box_w - 4)

            tail_lines = read_log_tail("/var/log/sovr-install.log", max_lines=inner_h, max_bytes=max(16384, inner_h * 512))
            if tail_lines:
                log_lines = tail_lines[-inner_h:]
            else:
                log_lines = log_lines[-inner_h:]

            title_hdr = "─ Registro en vivo (/var/log/sovr-install.log) "
            top_border = "┌" + title_hdr + "─" * max(1, box_w - len(title_hdr) - 2) + "┐"
            bot_border = "└" + "─" * max(1, box_w - 2) + "┘"
            safe_add(self.stdscr, box_top, left, top_border[:box_w], curses.color_pair(Colors.ACCENT) | curses.A_DIM)
            for row_i in range(inner_h):
                txt = log_lines[row_i][:inner_w] if row_i < len(log_lines) else ""
                row_str = f"│ {txt.ljust(inner_w)} │"
                safe_add(self.stdscr, box_top + 1 + row_i, left, row_str[:box_w], curses.A_DIM)
            safe_add(self.stdscr, box_top + inner_h + 1, left, bot_border[:box_w], curses.color_pair(Colors.ACCENT) | curses.A_DIM)

            self.stdscr.refresh()
            rc = proc.poll()
            if rc is not None:
                rem = proc.stdout.read() if proc.stdout else ""
                for extra in rem.splitlines():
                    parsed = parse_step_line(extra)
                    if parsed:
                        cur_phase, _, target_pct, status_txt = parsed
                    elif extra.strip():
                        log_lines.append(extra.strip())
                final_tail = read_log_tail("/var/log/sovr-install.log", max_lines=inner_h, max_bytes=max(16384, inner_h * 512))
                if final_tail:
                    log_lines = final_tail
                break
            time.sleep(0.08)

        if os.path.exists(cfg_path):
            os.remove(cfg_path)

        btn = 0
        while True:
            if rc == 0:
                top, left, _, width = draw_chrome(self.stdscr, 8, self.hw_badge, "[←/→/Tab] Elegir   [Enter] Confirmar")
                y = self.draw_section_title(top, left, width, "Instalación Completada con Éxito", f"Pool OpenZFS zroot desplegado en {', '.join(self.cfg['disks'])}")
                safe_add(self.stdscr, y, left, "• Entorno activo : zroot/ROOT/sovr-A (espejo base en sovr-B)", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 1, left, "• Gestor UEFI    : ZFSBootMenu en EFI/SOVR y fallback BOOTX64.EFI", curses.color_pair(Colors.OK))
                panel_host = (
                    self.cfg["net_cidr"].split("/")[0]
                    if self.cfg.get("net_mode") == "static" and self.cfg.get("net_cidr")
                    else f"{self.cfg['hostname']}.local"
                )
                safe_add(self.stdscr, y + 2, left, f"• Administrador  : {self.cfg['admin_user']} (https://{panel_host}:9090)", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 3, left, f"• Propósito      : {sovr_catalog.get_purpose(self.cfg['purpose'])['short']}", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 5, left, "Retira la ISO/USB antes de arrancar desde el disco instalado.", curses.color_pair(Colors.WARN) | curses.A_BOLD)
                b0 = curses.color_pair(Colors.SELECTED if btn == 0 else Colors.ACCENT) | curses.A_BOLD
                b1 = curses.color_pair(Colors.SELECTED if btn == 1 else Colors.SIDEBAR_PEND)
                safe_add(self.stdscr, y + 7, left, " [ Reiniciar ahora ] ", b0)
                safe_add(self.stdscr, y + 7, left + 24, " [ Quedarme en Live ] ", b1)
                self.stdscr.refresh()
                ch = self.stdscr.getch()
                if ch in (curses.KEY_LEFT, curses.KEY_RIGHT, 9):
                    btn = 1 - btn
                elif ch in (10, 13, curses.KEY_ENTER):
                    if btn == 0:
                        subprocess.run(["systemctl", "reboot"], check=False)
                    return 0
            else:
                top, left, _, width = draw_chrome(self.stdscr, 8, self.hw_badge, "[Enter/Esc] Salir")
                y = self.draw_section_title(top, left, width, "Error durante la instalación", f"Código de salida {rc} · revisa /var/log/sovr-install.log")
                show_err = log_lines[-12:]
                for idx_l, l in enumerate(show_err):
                    safe_add(self.stdscr, y + idx_l, left, l[: width - 2], curses.color_pair(Colors.ERR))
                safe_add(self.stdscr, y + len(show_err) + 2, left, " [ Salir ] ", curses.color_pair(Colors.DANGER_BTN) | curses.A_BOLD)
                self.stdscr.refresh()
                ch = self.stdscr.getch()
                if ch in (10, 13, curses.KEY_ENTER, 27, ord("q")):
                    return rc


def run_self_test() -> None:
    """Valida catálogo, YAML, detección VirtualBox, parseo lsblk, validadores y log largo."""
    sovr_catalog.run_self_test()

    vb_yes, lbl_yes = detect_virtualbox({"sys_vendor": "innotek GmbH", "product_name": "VirtualBox", "board_name": "VirtualBox"}, "")
    assert vb_yes and "VirtualBox" in lbl_yes

    vb_no, _ = detect_virtualbox({"sys_vendor": "SOVR Systems", "product_name": "SOVR Node Generic", "board_name": "X86_64_MAINBOARD"}, "none")
    assert not vb_no

    vmw_yes, vmw_lbl = detect_vmware({"sys_vendor": "VMware, Inc.", "product_name": "VMware20,1", "board_name": "440BX"}, "")
    assert vmw_yes and "VMware" in vmw_lbl
    vmw_no, _ = detect_vmware({"sys_vendor": "SOVR Systems", "product_name": "SOVR Node Generic", "board_name": "X86_64_MAINBOARD"}, "none")
    assert not vmw_no

    sample_lsblk = "\n".join([
        "/dev/sda|32G|VBOX HARDDISK|sata|disk",
        "/dev/sdb|120G|KINGSTON SA400|sata|disk",
        "/dev/sr0|861M|VBOX CD-ROM|sata|rom",
        "/dev/loop0|700M|||loop",
    ])
    parsed = parse_lsblk_disks(sample_lsblk, live_parent="/dev/sda")
    assert len(parsed) == 1 and parsed[0]["path"] == "/dev/sdb", parsed

    assert validate_hostname("sovr-node") is None
    assert validate_hostname("SOVR_BAD") is not None
    assert validate_username("sovr") is None
    assert validate_username("root") is not None
    assert validate_cidr("192.168.1.50/24") is None
    assert validate_cidr("192.168.1.50") is not None
    assert validate_ipv4("192.168.1.1") is None
    assert validate_dns_list("1.1.1.1 8.8.8.8") is None
    assert validate_dns_list("bad-dns") is not None
    assert parse_step_line("@@STEP 4/8 50 Clonando squashfs...@@") == (4, 8, 50, "Clonando squashfs...")

    fd_log, tmp_log = tempfile.mkstemp(prefix="sovr-log-test-")
    try:
        with os.fdopen(fd_log, "w", encoding="utf-8") as fh:
            for i in range(1, 31):
                fh.write(f"linea_{i}\n")
        tail20 = read_log_tail(tmp_log, max_lines=20)
        assert len(tail20) == 20 and tail20[0] == "linea_11" and tail20[-1] == "linea_30", tail20

        with open(tmp_log, "w", encoding="utf-8") as fh:
            fh.write("a 1%\rb 99%\n")
        assert read_log_tail(tmp_log, max_lines=6) == ["b 99%"]
    finally:
        if os.path.exists(tmp_log):
            os.remove(tmp_log)
    print("SELF_TEST_OK")


def main() -> int:
    if "--self-test" in sys.argv:
        run_self_test()
        return 0

    apply_cmd = os.environ.get("SOVR_INSTALL_APPLY_BIN")
    if not apply_cmd:
        local_apply = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sovr-install")
        apply_cmd = local_apply if os.path.isfile(local_apply) else "/usr/local/sbin/sovr-install"

    return curses.wrapper(lambda stdscr: InstallerApp(stdscr, apply_cmd).run())


if __name__ == "__main__":
    sys.exit(main())
