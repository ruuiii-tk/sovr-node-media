#!/usr/bin/env python3
"""SOVR Node OS 1.0 — Instalador TUI moderno (curses, stdlib puro)."""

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


STEPS = [
    ("Bienvenida y Pacta Clara", "Licencias de software libre"),
    ("Idioma y Zona", "Locale, teclado y reloj"),
    ("Red del Servidor", "DHCP automático o IP estática"),
    ("Discos OpenZFS", "Topología single / mirror"),
    ("Identidad y Acceso", "Hostname y usuario sudo"),
    ("Módulos y Hardware", "VirtualBox GA y kiosco UI"),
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
    "Módulos opcionales e initramfs + BGRT",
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


def read_log_tail(path: str = "/var/log/sovr-install.log", max_lines: int = 6) -> list[str]:
    """Lee las últimas líneas limpias del registro, normalizando retornos de carro."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 6144))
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
    """Dibuja cabecera, sidebar lateral (si cabe) y barra inferior; devuelve (top, left, height, width) útil."""
    stdscr.erase()
    h, w = stdscr.getmaxyx()

    title_l = "  SOVR NODE OS 1.0  ·  Instalador Bare Metal OpenZFS"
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
        for idx, (label, sub) in enumerate(STEPS):
            if y + 1 >= h - 2:
                break
            if idx < active_step:
                mark, attr = "✓", curses.color_pair(Colors.SIDEBAR_DONE) | curses.A_BOLD
            elif idx == active_step:
                mark, attr = "●", curses.color_pair(Colors.SIDEBAR_CURR) | curses.A_BOLD
            else:
                mark, attr = "○", curses.color_pair(Colors.SIDEBAR_PEND) | curses.A_DIM
            safe_add(stdscr, y, 2, f"{mark} {label[:side_w - 4]}", attr)
            if idx == active_step:
                safe_add(stdscr, y + 1, 4, sub[:side_w - 6], curses.color_pair(Colors.SIDEBAR_CURR))
                y += 3
            else:
                y += 2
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
        self.is_vbox, self.hw_badge = detect_virtualbox()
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
            "hostname": "sovr-node",
            "admin_user": "sovr",
            "password": "",
            "password2": "",
            "install_vbox_guest": self.is_vbox,
            "install_ui": False,
        }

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
            self.step_modules,
            self.step_summary,
        ]
        idx = 0
        while 0 <= idx < len(handlers):
            rc = handlers[idx]()
            if rc == 1:
                idx += 1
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
                "Bienvenido a SOVR Node OS 1.0",
                "Servidor soberano bare metal · Debian 13 (trixie) + OpenZFS A/B",
            )
            bullets = [
                ("• Soberanía local:", "sin telemetría, sin cuentas en la nube ni rastreadores."),
                ("• Entornos A/B OpenZFS:", "zroot/ROOT/sovr-A y sovr-B aislados de zroot/DATA."),
                ("• Arranque UEFI directo:", "ZFSBootMenu dual con snapshot base automático."),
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
            top, left, _, width = draw_chrome(self.stdscr, 3, self.hw_badge, "[↑/↓] Mover   [Espacio] Elegir disco   [Enter] Siguiente   [Esc] Atrás")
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

            btn_idx = len(self.disks) + 1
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
            elif ch in (10, 13, curses.KEY_ENTER):
                if row < btn_idx and self.disks:
                    if row >= 1 and self.disks[row - 1]["path"] not in self.cfg["disks"]:
                        dpath = self.disks[row - 1]["path"]
                        self.cfg["disks"] = [dpath] if self.cfg["topology"] == "single" else (self.cfg["disks"] + [dpath])[:2]
                    row = btn_idx
                else:
                    need = 2 if self.cfg["topology"] == "mirror" else 1
                    if len(self.cfg["disks"]) != need:
                        err_msg = f"Selecciona exactamente {need} disco(s) para topología '{self.cfg['topology']}'."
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
                        or ("La contraseña no puede estar vacía." if not self.cfg["password"] else "")
                        or ("Las contraseñas no coinciden." if self.cfg["password"] != self.cfg["password2"] else "")
                    )
                    if not err_msg:
                        return 1
            elif ch == 27:
                return -1

    def step_modules(self) -> int:
        row = 0
        while True:
            top, left, _, width = draw_chrome(self.stdscr, 5, self.hw_badge, "[↑/↓] Mover   [Espacio] Activar/Desactivar   [Enter] Siguiente   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Opciones de Hardware y Módulos", "Detección automática del entorno y componentes bajo demanda")

            vb_mark = "[x]" if self.cfg["install_vbox_guest"] else "[ ]"
            ui_mark = "[x]" if self.cfg["install_ui"] else "[ ]"
            vb_note = f"Detectado {self.hw_badge} (recomendado; requiere red o CD)" if self.is_vbox else f"Hardware '{self.hw_badge}': no necesario en bare metal"

            safe_add(
                self.stdscr, y, left,
                f"{'▶ ' if row == 0 else '  '}{vb_mark} Instalar VirtualBox Guest Additions",
                curses.color_pair(Colors.SELECTED if row == 0 else (Colors.OK if self.cfg["install_vbox_guest"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD,
            )
            safe_add(self.stdscr, y + 1, left + 6, vb_note, curses.color_pair(Colors.OK if self.is_vbox else Colors.SIDEBAR_PEND) | curses.A_DIM)

            safe_add(
                self.stdscr, y + 3, left,
                f"{'▶ ' if row == 1 else '  '}{ui_mark} Instalar módulo gráfico local 'sovr ui' (cage + firefox-esr)",
                curses.color_pair(Colors.SELECTED if row == 1 else (Colors.OK if self.cfg["install_ui"] else Colors.SIDEBAR_PEND)) | curses.A_BOLD,
            )
            safe_add(self.stdscr, y + 4, left + 6, "Opcional; también puedes instalarlo luego con 'sudo sovr modules install ui'", curses.A_DIM)

            safe_add(self.stdscr, y + 6, left, " [ Continuar ] ", curses.color_pair(Colors.SELECTED if row == 2 else Colors.ACCENT) | curses.A_BOLD)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch in (curses.KEY_UP, ord("k")):
                row = (row - 1) % 3
            elif ch in (curses.KEY_DOWN, ord("j"), 9):
                row = (row + 1) % 3
            elif ch == ord(" "):
                if row == 0:
                    self.cfg["install_vbox_guest"] = not self.cfg["install_vbox_guest"]
                elif row == 1:
                    self.cfg["install_ui"] = not self.cfg["install_ui"]
            elif ch in (10, 13, curses.KEY_ENTER):
                if row < 2:
                    row += 1
                else:
                    return 1
            elif ch == 27:
                return -1

    def step_summary(self) -> int:
        btn = 1  # por seguridad inicia en [ Atrás ], no en BORRAR
        while True:
            top, left, _, width = draw_chrome(self.stdscr, 6, self.hw_badge, "[←/→/Tab] Botón   [Enter] Confirmar   [Esc] Atrás")
            y = self.draw_section_title(top, left, width, "Confirmación Final Destructiva", "Revisa todos los datos antes de borrar e instalar")

            net_str = "DHCP automático" if self.cfg["net_mode"] == "dhcp" else f"Estática {self.cfg['net_cidr']} ({self.cfg['net_iface']}, GW {self.cfg['net_gw']})"
            rows = [
                ("Topología ZFS", f"{self.cfg['topology']}  →  {', '.join(self.cfg['disks'])}"),
                ("Hostname", self.cfg["hostname"]),
                ("Usuario admin", f"{self.cfg['admin_user']} (sudo; root bloqueado)"),
                ("Idioma / Teclado", f"{self.cfg['locale']} / {self.cfg['keymap']} ({self.cfg['timezone']})"),
                ("Red", net_str),
                ("VirtualBox GA", "Sí (autoinstalar Guest Additions)" if self.cfg["install_vbox_guest"] else "No"),
                ("Módulo sovr ui", "Sí (instalar tras clonado)" if self.cfg["install_ui"] else "No (bajo demanda luego)"),
            ]
            for k, v in rows:
                safe_add(self.stdscr, y, left, f"{k:<18}:", curses.A_DIM)
                safe_add(self.stdscr, y, left + 20, v, curses.A_BOLD)
                y += 1

            y += 1
            safe_add(self.stdscr, y, left, "¡ATENCIÓN! Se destruirán todos los datos en los discos seleccionados.", curses.color_pair(Colors.WARN) | curses.A_BOLD)
            y += 2

            b0 = curses.color_pair(Colors.DANGER_BTN if btn == 0 else Colors.ERR) | curses.A_BOLD
            b1 = curses.color_pair(Colors.SELECTED if btn == 1 else Colors.ACCENT) | curses.A_BOLD
            b2 = curses.color_pair(Colors.SELECTED if btn == 2 else Colors.SIDEBAR_PEND)
            safe_add(self.stdscr, y, left, " [ BORRAR DISCO(S) E INSTALAR ] ", b0)
            safe_add(self.stdscr, y, left + 34, " [ Atrás ] ", b1)
            safe_add(self.stdscr, y, left + 47, " [ Cancelar ] ", b2)
            self.stdscr.refresh()

            ch = self.stdscr.getch()
            if ch == curses.KEY_LEFT:
                btn = (btn - 1) % 3
            elif ch in (curses.KEY_RIGHT, 9):
                btn = (btn + 1) % 3
            elif ch == 27:
                return -1
            elif ch in (10, 13, curses.KEY_ENTER):
                if btn == 0:
                    return 1
                if btn == 1:
                    return -1
                return 99

    def step_install(self) -> int:
        payload = {k: v for k, v in self.cfg.items() if k != "password2"}
        fd, cfg_path = tempfile.mkstemp(prefix="sovr-install-", suffix=".json", dir="/run" if os.access("/run", os.W_OK) else None)
        os.chmod(cfg_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)

        cur_phase = 1
        pct = 2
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
                    cur_phase, _, pct, status_txt = parsed
                elif line:
                    log_lines.append(line)
                    log_lines = log_lines[-6:]

            tail_lines = read_log_tail("/var/log/sovr-install.log", 6)
            if tail_lines:
                log_lines = tail_lines

            top, left, _, width = draw_chrome(self.stdscr, 7, self.hw_badge, "Instalación en curso — no apagues ni desconectes el equipo")
            y = self.draw_section_title(top, left, width, "Desplegando SOVR Node OS 1.0", status_txt)

            bar_w = max(20, min(52, width - 10))
            filled = int(bar_w * max(0, min(100, pct)) / 100)
            safe_add(self.stdscr, y, left, "[", curses.color_pair(Colors.ACCENT))
            safe_add(self.stdscr, y, left + 1, " " * filled, curses.color_pair(Colors.BAR_FILL))
            safe_add(self.stdscr, y, left + 1 + filled, "·" * (bar_w - filled), curses.A_DIM)
            safe_add(self.stdscr, y, left + 1 + bar_w, f"] {pct:3d}%", curses.color_pair(Colors.ACCENT) | curses.A_BOLD)
            y += 2

            for i, name in enumerate(APPLY_PHASES, start=1):
                if i < cur_phase or (proc.poll() == 0 and i <= TOTAL_APPLY_PHASES):
                    tag, attr = "[OK]", curses.color_pair(Colors.OK) | curses.A_BOLD
                elif i == cur_phase:
                    tag, attr = "[..]", curses.color_pair(Colors.ACCENT) | curses.A_BOLD
                else:
                    tag, attr = "[  ]", curses.A_DIM
                safe_add(self.stdscr, y, left, f"{tag} [{i}/{TOTAL_APPLY_PHASES}] {name}", attr)
                y += 1

            y += 1
            safe_add(self.stdscr, y, left, "Registro en vivo (/var/log/sovr-install.log):", curses.A_DIM)
            for idx_l, l in enumerate(log_lines, start=1):
                safe_add(self.stdscr, y + idx_l, left, l[: width - 2], curses.A_DIM)

            self.stdscr.refresh()
            rc = proc.poll()
            if rc is not None:
                rem = proc.stdout.read() if proc.stdout else ""
                for extra in rem.splitlines():
                    parsed = parse_step_line(extra)
                    if parsed:
                        cur_phase, _, pct, status_txt = parsed
                    elif extra.strip():
                        log_lines.append(extra.strip())
                        log_lines = log_lines[-6:]
                final_tail = read_log_tail("/var/log/sovr-install.log", 6)
                if final_tail:
                    log_lines = final_tail
                break
            time.sleep(0.08)

        if os.path.exists(cfg_path):
            os.remove(cfg_path)

        btn = 0
        while True:
            if rc == 0:
                top, left, _, width = draw_chrome(self.stdscr, 7, self.hw_badge, "[←/→/Tab] Elegir   [Enter] Confirmar")
                y = self.draw_section_title(top, left, width, "Instalación Completada con Éxito", f"Pool OpenZFS zroot desplegado en {', '.join(self.cfg['disks'])}")
                safe_add(self.stdscr, y, left, "• Entorno activo : zroot/ROOT/sovr-A (espejo base en sovr-B)", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 1, left, "• Gestor UEFI    : ZFSBootMenu en EFI/SOVR y fallback BOOTX64.EFI", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 2, left, f"• Administrador  : {self.cfg['admin_user']} (Panel web en :9090)", curses.color_pair(Colors.OK))
                safe_add(self.stdscr, y + 4, left, "Retira la ISO/USB antes de arrancar desde el disco instalado.", curses.color_pair(Colors.WARN) | curses.A_BOLD)
                b0 = curses.color_pair(Colors.SELECTED if btn == 0 else Colors.ACCENT) | curses.A_BOLD
                b1 = curses.color_pair(Colors.SELECTED if btn == 1 else Colors.SIDEBAR_PEND)
                safe_add(self.stdscr, y + 6, left, " [ Reiniciar ahora ] ", b0)
                safe_add(self.stdscr, y + 6, left + 24, " [ Quedarme en Live ] ", b1)
                self.stdscr.refresh()
                ch = self.stdscr.getch()
                if ch in (curses.KEY_LEFT, curses.KEY_RIGHT, 9):
                    btn = 1 - btn
                elif ch in (10, 13, curses.KEY_ENTER):
                    if btn == 0:
                        subprocess.run(["systemctl", "reboot"], check=False)
                    return 0
            else:
                top, left, _, width = draw_chrome(self.stdscr, 7, self.hw_badge, "[Enter/Esc] Salir")
                y = self.draw_section_title(top, left, width, "Error durante la instalación", f"Código de salida {rc} · revisa /var/log/sovr-install.log")
                for idx_l, l in enumerate(log_lines):
                    safe_add(self.stdscr, y + idx_l, left, l[: width - 2], curses.color_pair(Colors.ERR))
                safe_add(self.stdscr, y + len(log_lines) + 2, left, " [ Salir ] ", curses.color_pair(Colors.DANGER_BTN) | curses.A_BOLD)
                self.stdscr.refresh()
                ch = self.stdscr.getch()
                if ch in (10, 13, curses.KEY_ENTER, 27, ord("q")):
                    return rc


def run_self_test() -> None:
    """Valida detección VirtualBox, parseo lsblk, validadores y marcador @@STEP sin tocar discos."""
    vb_yes, lbl_yes = detect_virtualbox({"sys_vendor": "innotek GmbH", "product_name": "VirtualBox", "board_name": "VirtualBox"}, "")
    assert vb_yes and "VirtualBox" in lbl_yes

    vb_no, _ = detect_virtualbox({"sys_vendor": "SOVR Systems", "product_name": "SOVR Node Generic", "board_name": "X86_64_MAINBOARD"}, "none")
    assert not vb_no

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
            fh.write("linea1\nprogreso 10%\rprogreso 50%\rprogreso 100%\n\nlinea3\nlinea4\nlinea5\nlinea6\nlinea7\nlinea8\n")
        tail = read_log_tail(tmp_log, max_lines=6)
        assert len(tail) == 6 and tail[0] == "linea3" and tail[-1] == "linea8", tail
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
