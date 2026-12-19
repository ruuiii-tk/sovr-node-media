#!/usr/bin/env python3
"""SOVR Node OS — Catálogo de propósitos, paquetes modulares y autoinstall YAML."""

from __future__ import annotations

import ipaddress
import os
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request
from typing import Any

PKG_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,63}$")
NFT_PORT_RE = re.compile(r"^(tcp|udp)/(\d{1,5})$")
SSH_KEY_RE = re.compile(
    r"^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com)\s+\S+"
)

ALLOWED_MODULES = frozenset({"ui", "tfg-media", "cockpit", "files", "vbox-guest", "vmware-guest"})

SERVER_PURPOSES: list[dict[str, Any]] = [
    {
        "id": "none",
        "label": "0. Lo instalaré luego (Base mínima SOVR)",
        "short": "Base mínima",
        "desc": "Instalación 100 % offline: OpenZFS A/B, ZFSBootMenu, Cockpit, Podman y hardening.",
        "modules": [],
        "apt_packages": [],
        "nft_ports": [],
        "enable_services": [],
    },
    {
        "id": "autoinstall",
        "label": "1. Piloto automático desde archivo YAML",
        "short": "Autoinstall YAML",
        "desc": "Carga sovr-autoinstall.yaml desde ruta local, USB SOVR-AUTO o URL HTTPS.",
        "modules": [],
        "apt_packages": [],
        "nft_ports": [],
        "enable_services": [],
    },
    {
        "id": "custom",
        "label": "2. Déjame elegir (Catálogo modular online)",
        "short": "Catálogo a medida",
        "desc": "Abre categorías desplegables para elegir exactamente los roles y paquetes online.",
        "modules": [],
        "apt_packages": [],
        "nft_ports": [],
        "enable_services": [],
    },
    {
        "id": "sovr-media",
        "label": "3. SOVR Node Media (Stack TFG ASIR)",
        "short": "SOVR Node Media",
        "desc": "WireGuard + VA-API + Podman Compose + reglas HTTPS/443 y WireGuard/51820.",
        "modules": ["tfg-media"],
        "apt_packages": ["podman-compose"],
        "nft_ports": ["tcp/443", "udp/51820"],
        "enable_services": [],
    },
    {
        "id": "web",
        "label": "4. Servidor Web y Proxy Inverso TLS",
        "short": "Web / Proxy TLS",
        "desc": "Nginx + Certbot TLS en última versión APT con apertura de puertos 80 y 443.",
        "modules": [],
        "apt_packages": ["nginx", "certbot", "python3-certbot-nginx"],
        "nft_ports": ["tcp/80", "tcp/443"],
        "enable_services": ["nginx"],
    },
    {
        "id": "nas",
        "label": "5. NAS y Almacenamiento Soberano (OpenZFS)",
        "short": "NAS ZFS (SMB/NFS)",
        "desc": "Samba SMB3 + NFSv4 + Sanoid/Syncoid para snapshots y replicación ZFS.",
        "modules": [],
        "apt_packages": ["samba", "nfs-kernel-server", "sanoid"],
        "nft_ports": ["tcp/445", "tcp/2049"],
        "enable_services": ["smbd", "nfs-server"],
    },
    {
        "id": "containers",
        "label": "6. Host de Contenedores (Podman + Quadlets)",
        "short": "Host Contenedores",
        "desc": "Podman Compose + Skopeo + Buildah con auto-actualización de contenedores.",
        "modules": [],
        "apt_packages": ["podman-compose", "skopeo", "buildah"],
        "nft_ports": [],
        "enable_services": ["podman-auto-update.timer"],
    },
    {
        "id": "database",
        "label": "7. Servidor de Bases de Datos (MariaDB + PostgreSQL)",
        "short": "Bases de Datos",
        "desc": "MariaDB + PostgreSQL integrados con datasets OpenZFS de bloque optimizado.",
        "modules": [],
        "apt_packages": ["mariadb-server", "postgresql"],
        "nft_ports": [],
        "enable_services": ["mariadb", "postgresql"],
    },
    {
        "id": "perimeter",
        "label": "8. Perímetro, VPN WireGuard y DNS local",
        "short": "Perímetro VPN/DNS",
        "desc": "WireGuard + Unbound DNS recursivo DNSSEC + USBGuard contra dispositivos rogue.",
        "modules": [],
        "apt_packages": ["wireguard-tools", "unbound", "usbguard"],
        "nft_ports": ["udp/51820"],
        "enable_services": ["unbound"],
    },
    {
        "id": "kvm",
        "label": "9. Hipervisor KVM + Cockpit Machines",
        "short": "Hipervisor KVM",
        "desc": "QEMU/KVM + libvirt + virtinst + gestión gráfica en Cockpit (requiere VMX/SVM).",
        "modules": [],
        "apt_packages": ["qemu-system-x86", "libvirt-daemon-system", "virtinst", "cockpit-machines"],
        "nft_ports": [],
        "enable_services": ["libvirtd"],
        "requires_kvm": True,
    },
]

CATALOG_CATEGORIES: list[dict[str, Any]] = [
    {
        "id": "ui_mgmt",
        "label": "Interfaz local y Gestión",
        "items": [
            {
                "id": "ui_local",
                "label": "Visor kiosco local 'sovr ui' (cage + WebKitGTK 6.0)",
                "desc": "Modo consola gráfica ligera para abrir Cockpit en pantalla local.",
                "modules": ["ui"],
                "apt_packages": [],
                "nft_ports": [],
                "enable_services": [],
            },
            {
                "id": "cockpit_machines",
                "label": "Cockpit Machines (gestión de VMs KVM)",
                "desc": "Pestaña web en :9090 para máquinas virtuales libvirt.",
                "modules": [],
                "apt_packages": ["cockpit-machines"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
    {
        "id": "web_proxy",
        "label": "Web y Proxy Inverso",
        "items": [
            {
                "id": "nginx",
                "label": "Nginx (proxy inverso / servidor web)",
                "desc": "Servidor HTTP/HTTPS con puertos tcp/80 y tcp/443 en nftables.",
                "modules": [],
                "apt_packages": ["nginx"],
                "nft_ports": ["tcp/80", "tcp/443"],
                "enable_services": ["nginx"],
            },
            {
                "id": "caddy",
                "label": "Caddy (HTTPS automático)",
                "desc": "Proxy moderno con TLS ACME automático (puertos tcp/80 y tcp/443).",
                "modules": [],
                "apt_packages": ["caddy"],
                "nft_ports": ["tcp/80", "tcp/443"],
                "enable_services": ["caddy"],
            },
            {
                "id": "certbot",
                "label": "Certbot + plugin Nginx (Let's Encrypt)",
                "desc": "Emisión y renovación automática de certificados TLS públicos.",
                "modules": [],
                "apt_packages": ["certbot", "python3-certbot-nginx"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
    {
        "id": "databases",
        "label": "Bases de Datos",
        "items": [
            {
                "id": "mariadb",
                "label": "MariaDB Server",
                "desc": "SGBD relacional compatible con MySQL sobre dataset ZFS 16K.",
                "modules": [],
                "apt_packages": ["mariadb-server"],
                "nft_ports": [],
                "enable_services": ["mariadb"],
            },
            {
                "id": "postgresql",
                "label": "PostgreSQL",
                "desc": "Base de datos relacional avanzada para aplicaciones de servidor.",
                "modules": [],
                "apt_packages": ["postgresql"],
                "nft_ports": [],
                "enable_services": ["postgresql"],
            },
            {
                "id": "redis",
                "label": "Redis Server",
                "desc": "Almacén en memoria clave-valor para colas y caché.",
                "modules": [],
                "apt_packages": ["redis-server"],
                "nft_ports": [],
                "enable_services": ["redis-server"],
            },
        ],
    },
    {
        "id": "nas_zfs",
        "label": "NAS y Almacenamiento ZFS",
        "items": [
            {
                "id": "samba",
                "label": "Samba (carpetas compartidas SMB3)",
                "desc": "Compartición Windows/macOS en LAN (puerto tcp/445).",
                "modules": [],
                "apt_packages": ["samba"],
                "nft_ports": ["tcp/445"],
                "enable_services": ["smbd"],
            },
            {
                "id": "nfs",
                "label": "NFS Kernel Server (NFSv4)",
                "desc": "Exportación de almacenamiento Linux de alto rendimiento (tcp/2049).",
                "modules": [],
                "apt_packages": ["nfs-kernel-server"],
                "nft_ports": ["tcp/2049"],
                "enable_services": ["nfs-server"],
            },
            {
                "id": "sanoid",
                "label": "Sanoid / Syncoid (snapshots ZFS)",
                "desc": "Políticas automáticas de snapshots y replicación incremental.",
                "modules": [],
                "apt_packages": ["sanoid"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
    {
        "id": "containers",
        "label": "Contenedores y Orquestación",
        "items": [
            {
                "id": "podman_compose",
                "label": "Podman Compose",
                "desc": "Orquestación declarativa YAML sobre Podman rootless.",
                "modules": [],
                "apt_packages": ["podman-compose"],
                "nft_ports": [],
                "enable_services": [],
            },
            {
                "id": "buildah_skopeo",
                "label": "Buildah + Skopeo",
                "desc": "Construcción e inspección de imágenes OCI sin demonio root.",
                "modules": [],
                "apt_packages": ["buildah", "skopeo"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
    {
        "id": "net_sec",
        "label": "Red, VPN y Seguridad Extra",
        "items": [
            {
                "id": "tfg_media",
                "label": "Módulo SOVR 'tfg-media' (VA-API + WireGuard + 443/51820)",
                "desc": "Aceleración multimedia y perfil de red base del stack SOVR Media.",
                "modules": ["tfg-media"],
                "apt_packages": [],
                "nft_ports": ["tcp/443", "udp/51820"],
                "enable_services": [],
            },
            {
                "id": "wireguard",
                "label": "WireGuard VPN (wireguard-tools)",
                "desc": "Túnel VPN moderno de baja latencia (puerto udp/51820).",
                "modules": [],
                "apt_packages": ["wireguard-tools"],
                "nft_ports": ["udp/51820"],
                "enable_services": [],
            },
            {
                "id": "unbound",
                "label": "Unbound (DNS recursivo + DNSSEC)",
                "desc": "Resolución DNS local validada y caché privada sin ISP.",
                "modules": [],
                "apt_packages": ["unbound"],
                "nft_ports": [],
                "enable_services": ["unbound"],
            },
            {
                "id": "usbguard",
                "label": "USBGuard (control de acceso USB)",
                "desc": "Bloqueo preventivo de periféricos USB no autorizados.",
                "modules": [],
                "apt_packages": ["usbguard"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
    {
        "id": "virt_cli",
        "label": "Virtualización y Utilidades CLI",
        "items": [
            {
                "id": "kvm",
                "label": "KVM + QEMU + libvirt + virtinst",
                "desc": "Hipervisor nativo Linux Tipo 1 (requiere VMX/SVM en CPU).",
                "modules": [],
                "apt_packages": ["qemu-system-x86", "libvirt-daemon-system", "virtinst"],
                "nft_ports": [],
                "enable_services": ["libvirtd"],
            },
            {
                "id": "cli_tools",
                "label": "Utilidades de administración (htop, iotop-c, ncdu, mc, git)",
                "desc": "Herramientas rápidas de diagnóstico, disco y control de versiones.",
                "modules": [],
                "apt_packages": ["htop", "iotop-c", "ncdu", "mc", "git"],
                "nft_ports": [],
                "enable_services": [],
            },
        ],
    },
]

_PURPOSE_BY_ID = {p["id"]: p for p in SERVER_PURPOSES}
_ITEM_BY_ID = {
    item["id"]: item
    for cat in CATALOG_CATEGORIES
    for item in cat["items"]
}


def validate_pkg_name(name: str) -> str | None:
    """Valida que un nombre de paquete Debian no contenga metacaracteres ni inyección."""
    if not isinstance(name, str) or not PKG_NAME_RE.match(name.strip()):
        return f"Nombre de paquete APT inválido: {name!r}"
    return None


def validate_ssh_key(line: str) -> str | None:
    """Valida el formato básico de una clave pública OpenSSH."""
    if not isinstance(line, str) or "\n" in line or not SSH_KEY_RE.match(line.strip()):
        return "Clave pública SSH inválida (usa ssh-ed25519 / ssh-rsa / ecdsa / sk-ssh-ed25519)."
    return None


def validate_nft_port(spec: str) -> str | None:
    """Valida una especificación proto/puerto para reglas nftables."""
    if not isinstance(spec, str):
        return f"Puerto inválido: {spec!r}"
    m = NFT_PORT_RE.match(spec.strip().lower())
    if not m:
        return f"Formato de puerto inválido '{spec}' (usa tcp/443 o udp/51820)."
    port = int(m.group(2))
    if not 1 <= port <= 65535:
        return f"Número de puerto fuera de rango: {port}"
    return None


def has_kvm_virt() -> bool:
    """Detecta extensiones de virtualización hardware (Intel VMX / AMD SVM)."""
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("flags"):
                    flags = line.split(":", 1)[1].split()
                    if "vmx" in flags or "svm" in flags:
                        return True
    except OSError:
        pass
    return False


def get_purpose(purpose_id: str) -> dict[str, Any]:
    return _PURPOSE_BY_ID.get(purpose_id, _PURPOSE_BY_ID["none"])


def resolve_install_plan(
    purpose: str = "none",
    catalog_ids: list[str] | None = None,
    extra_modules: list[str] | None = None,
    extra_apt: list[str] | None = None,
) -> dict[str, list[str]]:
    """Combina propósito, catálogo elegido y extras en listas deduplicadas y validadas."""
    modules: list[str] = []
    apt_packages: list[str] = []
    nft_ports: list[str] = []
    enable_services: list[str] = []

    def add_unique(dst: list[str], items: list[str]) -> None:
        for it in items:
            if it and it not in dst:
                dst.append(it)

    p_def = _PURPOSE_BY_ID.get(purpose)
    if p_def:
        add_unique(modules, p_def.get("modules", []))
        add_unique(apt_packages, p_def.get("apt_packages", []))
        add_unique(nft_ports, p_def.get("nft_ports", []))
        add_unique(enable_services, p_def.get("enable_services", []))

    for cid in catalog_ids or []:
        c_def = _ITEM_BY_ID.get(cid)
        if c_def:
            add_unique(modules, c_def.get("modules", []))
            add_unique(apt_packages, c_def.get("apt_packages", []))
            add_unique(nft_ports, c_def.get("nft_ports", []))
            add_unique(enable_services, c_def.get("enable_services", []))

    for mod in extra_modules or []:
        if mod not in ALLOWED_MODULES:
            raise ValueError(f"Módulo SOVR desconocido: {mod}")
        add_unique(modules, [mod])

    for pkg in extra_apt or []:
        err = validate_pkg_name(pkg)
        if err:
            raise ValueError(err)
        add_unique(apt_packages, [pkg.strip()])

    return {
        "modules": sorted(modules),
        "apt_packages": sorted(apt_packages),
        "nft_ports": sorted(nft_ports),
        "enable_services": sorted(enable_services),
    }


def _strip_yaml_comment(line: str) -> str:
    in_quote: str | None = None
    for idx, ch in enumerate(line):
        if ch in ("'", '"'):
            if in_quote is None:
                in_quote = ch
            elif in_quote == ch:
                in_quote = None
        elif ch == "#" and in_quote is None:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx]
    return line


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in inner.split(",")]
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def _fallback_parse_yaml(text: str) -> Any:
    """Parser YAML ligero (stdlib puro) para el subconjunto del esquema SOVR v1."""
    tokens: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        cleaned = _strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((indent, cleaned.strip()))

    if not tokens:
        return {}

    def parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(tokens):
            return {}, idx
        cur_indent, cur_txt = tokens[idx]
        if cur_txt.startswith("- ") or cur_txt == "-":
            lst: list[Any] = []
            while idx < len(tokens):
                ind, txt = tokens[idx]
                if ind < min_indent or not (txt.startswith("- ") or txt == "-"):
                    break
                if ind != cur_indent:
                    break
                rest = txt[2:].strip() if txt.startswith("- ") else ""
                idx += 1
                if not rest:
                    sub, idx = parse_block(idx, ind + 1)
                    lst.append(sub)
                else:
                    lst.append(_parse_scalar(rest))
            return lst, idx

        mapping: dict[str, Any] = {}
        while idx < len(tokens):
            ind, txt = tokens[idx]
            if ind < min_indent or ind != cur_indent or txt.startswith("- "):
                break
            if ":" not in txt:
                raise ValueError(f"Línea YAML inválida: {txt}")
            key, rest = txt.split(":", 1)
            key = key.strip().strip("'\"")
            rest = rest.strip()
            idx += 1
            if not rest:
                if idx < len(tokens) and tokens[idx][0] > ind:
                    sub, idx = parse_block(idx, tokens[idx][0])
                    mapping[key] = sub
                else:
                    mapping[key] = {}
            else:
                mapping[key] = _parse_scalar(rest)
        return mapping, idx

    result, _ = parse_block(0, tokens[0][0])
    return result


def parse_yaml_text(text: str, force_stdlib: bool = False) -> dict[str, Any]:
    """Parsea texto YAML usando PyYAML si está disponible, o fallback stdlib."""
    if not force_stdlib:
        try:
            import yaml  # type: ignore

            loaded = yaml.safe_load(text)
            if loaded is None:
                return {}
            if not isinstance(loaded, dict):
                raise ValueError("El archivo YAML debe contener un mapeo raíz (clave: valor).")
            return loaded
        except ImportError:
            pass
    loaded = _fallback_parse_yaml(text)
    if not isinstance(loaded, dict):
        raise ValueError("El archivo YAML debe contener un mapeo raíz (clave: valor).")
    return loaded


def load_autoinstall_yaml(source: str) -> dict[str, Any]:
    """Carga un archivo YAML de autoinstall desde ruta local o URL HTTP/HTTPS."""
    parsed = urllib.parse.urlparse(source)
    if parsed.scheme in ("http", "https"):
        req = urllib.request.Request(source, headers={"User-Agent": "SOVR-Node-Installer/1.1"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            text = resp.read().decode("utf-8")
    else:
        if parsed.scheme not in ("", "file"):
            raise ValueError(f"Esquema de origen YAML no soportado: {parsed.scheme}")
        path = parsed.path if parsed.scheme == "file" else source
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    return parse_yaml_text(text)


def _yaml_quote(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def dump_autoinstall_yaml(cfg: dict[str, Any]) -> str:
    """Serializa la configuración del instalador a YAML v1 limpio sin contraseñas en claro."""
    purpose = cfg.get("purpose", "none")
    catalog = list(cfg.get("catalog", []))
    net_mode = cfg.get("net_mode", "dhcp")
    disks = list(cfg.get("disks", []))
    modules = sorted(set(cfg.get("extra_modules", [])))
    if cfg.get("install_ui") and "ui" not in modules:
        modules.append("ui")
    apt_pkgs = sorted(set(cfg.get("apt_packages", [])))

    lines = [
        "# SOVR Node OS 1.2 — Perfil de instalación automática (YAML v1)",
        "version: 1",
        f"locale: {_yaml_quote(str(cfg.get('locale', 'es_ES.UTF-8')))}",
        f"keymap: {_yaml_quote(str(cfg.get('keymap', 'es')))}",
        f"timezone: {_yaml_quote(str(cfg.get('timezone', 'Europe/Madrid')))}",
        "network:",
        f"  mode: {net_mode}",
        f"  iface: {_yaml_quote(str(cfg.get('net_iface', 'enp0s3')))}",
    ]
    if net_mode == "static":
        lines.extend([
            f"  cidr: {_yaml_quote(str(cfg.get('net_cidr', '')))}",
            f"  gw: {_yaml_quote(str(cfg.get('net_gw', '')))}",
            f"  dns: {_yaml_quote(str(cfg.get('net_dns', '1.1.1.1 8.8.8.8')))}",
        ])
    lines.extend([
        "storage:",
        f"  topology: {cfg.get('topology', 'single')}",
        "  disks: [" + ", ".join(_yaml_quote(str(d)) for d in disks) + "]" if disks else "  disks: auto",
        f"  encryption: {'true' if cfg.get('encrypt_zfs') else 'false'}",
        "identity:",
        f"  hostname: {_yaml_quote(str(cfg.get('hostname', 'sovr-node')))}",
        f"  admin_user: {_yaml_quote(str(cfg.get('admin_user', 'sovr')))}",
    ])
    if cfg.get("password_hash"):
        lines.append(f"  password_hash: {_yaml_quote(str(cfg['password_hash']))}")
    ssh_keys = [str(k).strip() for k in cfg.get("ssh_authorized_keys", []) if str(k).strip()]
    if ssh_keys:
        lines.append("  ssh_authorized_keys:")
        for k in ssh_keys:
            lines.append(f"    - {_yaml_quote(k)}")
    else:
        lines.append("  ssh_authorized_keys: []")

    lines.append(f"purpose: {_yaml_quote(str(purpose))}")
    lines.append(
        "catalog: [" + ", ".join(_yaml_quote(str(c)) for c in catalog) + "]"
        if catalog
        else "catalog: []"
    )
    lines.extend([
        "hardware:",
        f"  install_vbox_guest: {'true' if cfg.get('install_vbox_guest') else 'false'}",
        f"  install_vmware_guest: {'true' if cfg.get('install_vmware_guest') else 'false'}",
        f"  install_ui: {'true' if cfg.get('install_ui') else 'false'}",
        "modules: [" + ", ".join(_yaml_quote(m) for m in sorted(set(modules))) + "]"
        if modules
        else "modules: []",
        "apt_packages: [" + ", ".join(_yaml_quote(p) for p in apt_pkgs) + "]"
        if apt_pkgs
        else "apt_packages: []",
    ])
    return "\n".join(lines) + "\n"


def normalize_autoinstall_cfg(
    data: dict[str, Any],
    available_disks: list[dict[str, str]],
    is_vbox: bool,
    default_iface: str = "enp0s3",
    is_vmware: bool = False,
) -> dict[str, Any]:
    """Valida un diccionario YAML autoinstall y produce una configuración lista para apply."""
    if not isinstance(data, dict):
        raise ValueError("La configuración YAML debe ser un diccionario.")

    net = data.get("network") if isinstance(data.get("network"), dict) else {}
    stor = data.get("storage") if isinstance(data.get("storage"), dict) else {}
    ident = data.get("identity") if isinstance(data.get("identity"), dict) else {}
    hw = data.get("hardware") if isinstance(data.get("hardware"), dict) else {}

    locale = str(data.get("locale", "es_ES.UTF-8")).strip() or "es_ES.UTF-8"
    keymap = str(data.get("keymap", "es")).strip() or "es"
    timezone = str(data.get("timezone", "Europe/Madrid")).strip() or "Europe/Madrid"

    net_mode = str(net.get("mode", data.get("net_mode", "dhcp"))).strip().lower()
    if net_mode not in ("dhcp", "static"):
        raise ValueError(f"network.mode inválido: {net_mode}")
    net_iface = str(net.get("iface", data.get("net_iface", default_iface))).strip() or default_iface
    net_cidr = str(net.get("cidr", data.get("net_cidr", ""))).strip()
    net_gw = str(net.get("gw", data.get("net_gw", ""))).strip()
    net_dns = str(net.get("dns", data.get("net_dns", "1.1.1.1 8.8.8.8"))).strip()
    if net_mode == "static":
        ipaddress.IPv4Interface(net_cidr)
        ipaddress.IPv4Address(net_gw)
        tokens = [t for t in re.split(r"[\s,;]+", net_dns) if t]
        if not tokens:
            raise ValueError("network.dns vacío en modo estático.")
        for tok in tokens:
            ipaddress.IPv4Address(tok)

    topology = str(stor.get("topology", data.get("topology", "single"))).strip().lower()
    if topology not in ("single", "mirror"):
        raise ValueError(f"storage.topology inválido: {topology}")
    need_disks = 2 if topology == "mirror" else 1
    raw_disks = stor.get("disks", data.get("disks", "auto"))
    if raw_disks in ("auto", ["auto"], None, []):
        if len(available_disks) < need_disks:
            raise ValueError(f"Se necesitan {need_disks} disco(s) físico(s) para '{topology}' y solo hay {len(available_disks)}.")
        disks = [d["path"] for d in available_disks[:need_disks]]
    elif isinstance(raw_disks, list):
        disks = [str(d).strip() for d in raw_disks if str(d).strip()]
        if len(disks) != need_disks:
            raise ValueError(f"storage.disks requiere {need_disks} disco(s) para '{topology}'.")
    else:
        raise ValueError("storage.disks debe ser 'auto' o una lista de dispositivos.")

    encrypt_zfs = bool(stor.get("encryption", data.get("encrypt_zfs", False)))
    zfs_passphrase = str(stor.get("passphrase", data.get("zfs_passphrase", "")))
    if encrypt_zfs and len(zfs_passphrase) < 8:
        raise ValueError("storage.passphrase requiere al menos 8 caracteres cuando encryption=true.")

    hostname = str(ident.get("hostname", data.get("hostname", "sovr-node"))).strip()
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,62}$", hostname):
        raise ValueError(f"identity.hostname inválido: {hostname}")
    admin_user = str(ident.get("admin_user", data.get("admin_user", "sovr"))).strip()
    if admin_user == "root" or not re.match(r"^[a-z_][a-z0-9_-]{0,31}$", admin_user):
        raise ValueError(f"identity.admin_user inválido: {admin_user}")

    password = str(ident.get("password", data.get("password", "")))
    password_hash = str(ident.get("password_hash", data.get("password_hash", ""))).strip()
    raw_keys = ident.get("ssh_authorized_keys", data.get("ssh_authorized_keys", [])) or []
    if not isinstance(raw_keys, list):
        raise ValueError("identity.ssh_authorized_keys debe ser una lista.")
    ssh_keys = [str(k).strip() for k in raw_keys if str(k).strip()]
    for k in ssh_keys:
        err = validate_ssh_key(k)
        if err:
            raise ValueError(err)
    if not password and not password_hash and not ssh_keys:
        raise ValueError("El perfil YAML debe definir password, password_hash o ssh_authorized_keys.")

    purpose = str(data.get("purpose", "none")).strip() or "none"
    if purpose not in _PURPOSE_BY_ID or purpose == "autoinstall":
        raise ValueError(f"purpose inválido en YAML: {purpose}")

    raw_cat = data.get("catalog", []) or []
    if not isinstance(raw_cat, list):
        raise ValueError("catalog debe ser una lista de IDs del catálogo.")
    catalog_ids = [str(c).strip() for c in raw_cat if str(c).strip()]
    for cid in catalog_ids:
        if cid not in _ITEM_BY_ID:
            raise ValueError(f"ID de catálogo desconocido: {cid}")

    raw_vb = hw.get("install_vbox_guest", data.get("install_vbox_guest", "auto"))
    if isinstance(raw_vb, str) and raw_vb.strip().lower() == "auto":
        install_vbox_guest = is_vbox
    else:
        install_vbox_guest = bool(raw_vb)
    raw_vm = hw.get("install_vmware_guest", data.get("install_vmware_guest", "auto"))
    if isinstance(raw_vm, str) and raw_vm.strip().lower() == "auto":
        install_vmware_guest = is_vmware
    else:
        install_vmware_guest = bool(raw_vm)
    install_ui = bool(hw.get("install_ui", data.get("install_ui", False)))

    extra_modules = list(data.get("modules", []) or [])
    if install_ui and "ui" not in extra_modules:
        extra_modules.append("ui")
    extra_apt = list(data.get("apt_packages", []) or [])

    plan = resolve_install_plan(
        purpose=purpose,
        catalog_ids=catalog_ids,
        extra_modules=extra_modules,
        extra_apt=extra_apt,
    )
    if "ui" in plan["modules"]:
        install_ui = True

    return {
        "locale": locale,
        "keymap": keymap,
        "timezone": timezone,
        "net_mode": net_mode,
        "net_iface": net_iface,
        "net_cidr": net_cidr,
        "net_gw": net_gw,
        "net_dns": net_dns,
        "topology": topology,
        "disks": disks,
        "encrypt_zfs": encrypt_zfs,
        "zfs_passphrase": zfs_passphrase,
        "hostname": hostname,
        "admin_user": admin_user,
        "password": password,
        "password_hash": password_hash,
        "ssh_authorized_keys": ssh_keys,
        "purpose": purpose,
        "catalog": catalog_ids,
        "install_vbox_guest": install_vbox_guest,
        "install_vmware_guest": install_vmware_guest,
        "install_ui": install_ui,
        "extra_modules": [m for m in plan["modules"] if m != "ui"],
        "apt_packages": plan["apt_packages"],
        "nft_ports": plan["nft_ports"],
        "enable_services": plan["enable_services"],
    }


def find_autoinstall_source() -> str | None:
    """Busca sovr.autoinstall= en /proc/cmdline o YAML en medio etiquetado SOVR-AUTO."""
    try:
        cmdline = open("/proc/cmdline", "r", encoding="utf-8", errors="ignore").read()
        for tok in cmdline.split():
            if tok.startswith("sovr.autoinstall="):
                val = tok.split("=", 1)[1].strip()
                if val:
                    return val
    except OSError:
        pass

    label_dev = "/dev/disk/by-label/SOVR-AUTO"
    if os.path.exists(label_dev):
        mnt = tempfile.mkdtemp(prefix="sovr-auto-")
        try:
            subprocess.run(["mount", "-o", "ro", label_dev, mnt], check=True, capture_output=True)
            for cand in ("sovr-autoinstall.yaml", "autoinstall.yaml"):
                p = os.path.join(mnt, cand)
                if os.path.isfile(p):
                    return p
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def run_self_test() -> None:
    """Valida propósitos, catálogo, validadores de seguridad y round-trip YAML."""
    assert len(SERVER_PURPOSES) == 10
    assert len(CATALOG_CATEGORIES) == 7

    assert validate_pkg_name("podman-compose") is None
    assert validate_pkg_name("nginx; rm -rf /") is not None
    assert validate_ssh_key("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestUser rui@host") is None
    assert validate_ssh_key("bad-key\ninjected") is not None
    assert validate_nft_port("tcp/443") is None
    assert validate_nft_port("tcp/70000") is not None

    plan_media = resolve_install_plan("sovr-media", ["ui_local", "cli_tools"])
    assert set(plan_media["modules"]) == {"tfg-media", "ui"}
    assert "podman-compose" in plan_media["apt_packages"] and "htop" in plan_media["apt_packages"]
    assert set(plan_media["nft_ports"]) == {"tcp/443", "udp/51820"}

    sample_cfg = {
        "locale": "es_ES.UTF-8",
        "keymap": "es",
        "timezone": "Europe/Madrid",
        "net_mode": "static",
        "net_iface": "enp0s3",
        "net_cidr": "192.168.1.50/24",
        "net_gw": "192.168.1.1",
        "net_dns": "1.1.1.1 8.8.8.8",
        "topology": "single",
        "disks": ["/dev/sda"],
        "encrypt_zfs": True,
        "zfs_passphrase": "secret-zfs-should-not-leak",
        "hostname": "sovr-lab",
        "admin_user": "sovr",
        "password": "plain-should-not-leak",
        "ssh_authorized_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest sovr@lab"],
        "purpose": "web",
        "catalog": ["mariadb", "ui_local"],
        "install_vbox_guest": True,
        "install_ui": True,
        "apt_packages": ["tmux"],
    }
    yaml_txt = dump_autoinstall_yaml(sample_cfg)
    assert "plain-should-not-leak" not in yaml_txt
    assert "secret-zfs-should-not-leak" not in yaml_txt
    assert "encryption: true" in yaml_txt

    enc_bad_yaml = """
version: 1
network:
  mode: dhcp
storage:
  topology: single
  disks: auto
  encryption: true
identity:
  hostname: enc-node
  admin_user: sovr
  ssh_authorized_keys:
    - "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAutoKey sovr@auto"
purpose: none
"""
    try:
        normalize_autoinstall_cfg(
            parse_yaml_text(enc_bad_yaml, force_stdlib=True),
            available_disks=[{"path": "/dev/nvme0n1", "size": "256G", "model": "NVMe", "tran": "nvme"}],
            is_vbox=False,
        )
        raise AssertionError("Debió exigir storage.passphrase >= 8 caracteres.")
    except ValueError:
        pass

    enc_ok_yaml = enc_bad_yaml.replace("  encryption: true", '  encryption: true\n  passphrase: "MiFraseSeguraSOVR2026"')
    enc_norm = normalize_autoinstall_cfg(
        parse_yaml_text(enc_ok_yaml, force_stdlib=True),
        available_disks=[{"path": "/dev/nvme0n1", "size": "256G", "model": "NVMe", "tran": "nvme"}],
        is_vbox=False,
    )
    assert enc_norm["encrypt_zfs"] is True and enc_norm["zfs_passphrase"] == "MiFraseSeguraSOVR2026"

    for force_std in (False, True):
        parsed = parse_yaml_text(yaml_txt, force_stdlib=force_std)
        parsed["storage"]["passphrase"] = "MiFraseZfsValida!"
        norm = normalize_autoinstall_cfg(
            parsed,
            available_disks=[{"path": "/dev/sdb", "size": "64G", "model": "Test", "tran": "sata"}],
            is_vbox=True,
            default_iface="eth0",
        )
        assert norm["hostname"] == "sovr-lab"
        assert norm["install_ui"] is True
        assert "nginx" in norm["apt_packages"] and "mariadb-server" in norm["apt_packages"]
        assert "tcp/443" in norm["nft_ports"]

    auto_yaml = """
version: 1
network:
  mode: dhcp
storage:
  topology: single
  disks: auto
identity:
  hostname: auto-node
  admin_user: sovr
  ssh_authorized_keys:
    - "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAutoKey sovr@auto"
purpose: nas
hardware:
  install_vbox_guest: auto
  install_vmware_guest: auto
  install_ui: false
"""
    auto_norm = normalize_autoinstall_cfg(
        parse_yaml_text(auto_yaml, force_stdlib=True),
        available_disks=[{"path": "/dev/nvme0n1", "size": "256G", "model": "NVMe", "tran": "nvme"}],
        is_vbox=False,
        is_vmware=True,
    )
    assert auto_norm["disks"] == ["/dev/nvme0n1"]
    assert auto_norm["install_vbox_guest"] is False
    assert auto_norm["install_vmware_guest"] is True
    assert set(auto_norm["apt_packages"]) == {"nfs-kernel-server", "samba", "sanoid"}
    print("CATALOG_SELF_TEST_OK")


if __name__ == "__main__":
    import sys

    if "--self-test" in sys.argv:
        run_self_test()
    elif "--sample" in sys.argv:
        sample = {
            "locale": "es_ES.UTF-8",
            "keymap": "es",
            "timezone": "Europe/Madrid",
            "net_mode": "dhcp",
            "net_iface": "enp0s3",
            "topology": "single",
            "disks": [],
            "hostname": "sovr-node",
            "admin_user": "sovr",
            "ssh_authorized_keys": [],
            "purpose": "sovr-media",
            "catalog": ["cli_tools"],
            "install_vbox_guest": True,
            "install_ui": False,
        }
        print(dump_autoinstall_yaml(sample), end="")
