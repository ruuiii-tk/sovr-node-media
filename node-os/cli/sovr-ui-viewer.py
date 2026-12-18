#!/usr/bin/env python3
"""SOVR Node OS — Visor kiosco nativo ligero (GTK4 + WebKitGTK 6.0)."""

from __future__ import annotations

import os
import sys
import urllib.parse

DEFAULT_URL = "https://127.0.0.1:9090"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def normalize_target_url(raw: str | None) -> str:
    """Valida y normaliza la URL objetivo del panel local."""
    url = (raw or DEFAULT_URL).strip()
    if not url:
        return DEFAULT_URL
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"URL inválida para sovr-ui-viewer: {url}")
    return url


def is_loopback_host(host: str | None) -> bool:
    """Solo permite auto-aceptar TLS local en loopback."""
    return (host or "").strip().lower() in LOOPBACK_HOSTS


VM_SMOOTH_CSS = """
*, *::before, *::after {
  transition: none !important;
  animation: none !important;
  box-shadow: none !important;
  text-shadow: none !important;
  backdrop-filter: none !important;
}
"""


def parse_args(argv: list[str]) -> tuple[bool, str]:
    """Extrae flags (--vm) y normaliza la URL objetivo desde argv."""
    vm_mode = False
    raw_url: str | None = None
    for arg in argv:
        if arg == "--vm":
            vm_mode = True
        elif arg == "--self-test":
            continue
        elif raw_url is None:
            raw_url = arg
    return vm_mode, normalize_target_url(raw_url)


def launch_viewer(target_url: str, vm_mode: bool = False) -> int:
    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gdk, Gtk, WebKit

    data_dir = os.path.join(os.path.expanduser("~"), ".local", "share", "sovr-ui")
    cache_dir = os.path.join(os.path.expanduser("~"), ".cache", "sovr-ui")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    app = Gtk.Application(application_id="org.sovr.node.ui")
    retried_hosts: set[str] = set()

    def on_activate(gtk_app: Gtk.Application) -> None:
        gtk_settings = Gtk.Settings.get_default()
        if gtk_settings is not None:
            gtk_settings.set_property("gtk-application-prefer-dark-theme", True)
            gtk_settings.set_property("gtk-enable-animations", False)

        display = Gdk.Display.get_default()
        if display is not None:
            css_provider = Gtk.CssProvider()
            css_provider.load_from_data(b"""
window, window.background { background-color: #101216; }
.sovr-topbar { background-color: #101216; border-bottom: 1px solid #2A313D; padding: 2px 8px; min-height: 26px; }
.sovr-topbar-label { color: #94A3B8; font-size: 11px; }
.sovr-topbar-btn { background: transparent; color: #CBD5E1; border: 1px solid #2A313D; border-radius: 4px; padding: 1px 8px; min-height: 20px; font-size: 11px; }
.sovr-topbar-btn:hover { background-color: #1E293B; color: #FFFFFF; }
.sovr-topbar-exit:hover { background-color: #DC2626; color: #FFFFFF; border-color: #DC2626; }
""")
            Gtk.StyleContext.add_provider_for_display(
                display, css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

        session = WebKit.NetworkSession.new(data_dir, cache_dir)
        session.set_tls_errors_policy(WebKit.TLSErrorsPolicy.FAIL)

        webview = WebKit.WebView(network_session=session)
        bg = Gdk.RGBA()
        if bg.parse("#101216"):
            webview.set_background_color(bg)

        if vm_mode:
            ucm = webview.get_user_content_manager()
            if ucm is not None:
                sheet = WebKit.UserStyleSheet(
                    VM_SMOOTH_CSS,
                    WebKit.UserContentInjectedFrames.ALL_FRAMES,
                    WebKit.UserStyleLevel.USER,
                    None,
                    None,
                )
                ucm.add_style_sheet(sheet)

        settings = webview.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_enable_smooth_scrolling(False)

        ctx = webview.get_context() or WebKit.WebContext.get_default()
        if ctx is not None:
            ctx.set_preferred_languages(["es-ES", "es", "en-US"])

        def on_tls_error(wv: WebKit.WebView, failing_uri: str, certificate, _errors) -> bool:
            host = urllib.parse.urlparse(failing_uri).hostname or ""
            if is_loopback_host(host) and host not in retried_hosts:
                retried_hosts.add(host)
                session.allow_tls_certificate_for_host(certificate, host)
                wv.load_uri(failing_uri)
                return True
            return False

        webview.connect("load-failed-with-tls-errors", on_tls_error)
        webview.connect("context-menu", lambda *_args: True)

        win = Gtk.ApplicationWindow(application=gtk_app, title="SOVR Node OS")
        if os.environ.get("SOVR_IN_CAGE") == "1":
            win.set_decorated(False)

        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        topbar.add_css_class("sovr-topbar")

        lbl = Gtk.Label(label="SOVR Node OS 1.1 · TTY1")
        lbl.add_css_class("sovr-topbar-label")
        lbl.set_hexpand(True)
        lbl.set_halign(Gtk.Align.START)
        topbar.append(lbl)

        btn_reload = Gtk.Button(label="⟳ Recargar")
        btn_reload.add_css_class("sovr-topbar-btn")
        btn_reload.connect("clicked", lambda *_a: webview.reload())
        topbar.append(btn_reload)

        btn_zout = Gtk.Button(label="−")
        btn_zout.add_css_class("sovr-topbar-btn")
        btn_zout.connect("clicked", lambda *_a: webview.set_zoom_level(max(0.6, webview.get_zoom_level() - 0.1)))
        topbar.append(btn_zout)

        btn_zin = Gtk.Button(label="+")
        btn_zin.add_css_class("sovr-topbar-btn")
        btn_zin.connect("clicked", lambda *_a: webview.set_zoom_level(min(2.0, webview.get_zoom_level() + 0.1)))
        topbar.append(btn_zin)

        btn_exit = Gtk.Button(label="✕ Salir a TTY1")
        btn_exit.add_css_class("sovr-topbar-btn")
        btn_exit.add_css_class("sovr-topbar-exit")
        btn_exit.connect("clicked", lambda *_a: gtk_app.quit())
        topbar.append(btn_exit)

        webview.set_vexpand(True)
        webview.set_hexpand(True)

        root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        root_box.append(topbar)
        root_box.append(webview)
        win.set_child(root_box)

        key_ctrl = Gtk.EventControllerKey.new()
        key_ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

        def on_key_pressed(_ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
            ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
            alt = bool(state & Gdk.ModifierType.ALT_MASK)
            if (ctrl and keyval in (Gdk.KEY_q, Gdk.KEY_Q)) or (alt and keyval == Gdk.KEY_F4):
                gtk_app.quit()
                return True
            if keyval == Gdk.KEY_F11:
                topbar.set_visible(not topbar.get_visible())
                return True
            if keyval == Gdk.KEY_F5 or (ctrl and keyval in (Gdk.KEY_r, Gdk.KEY_R)):
                webview.reload()
                return True
            if ctrl and keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                webview.set_zoom_level(min(2.0, webview.get_zoom_level() + 0.1))
                return True
            if ctrl and keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                webview.set_zoom_level(max(0.6, webview.get_zoom_level() - 0.1))
                return True
            if ctrl and keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
                webview.set_zoom_level(1.0)
                return True
            return False

        key_ctrl.connect("key-pressed", on_key_pressed)
        win.add_controller(key_ctrl)
        if os.environ.get("SOVR_IN_CAGE") != "1":
            win.fullscreen()
        win.present()
        webview.grab_focus()
        webview.load_uri(target_url)

    app.connect("activate", on_activate)
    return app.run(None)


def run_self_test() -> None:
    assert normalize_target_url(None) == DEFAULT_URL
    assert normalize_target_url("https://127.0.0.1:9090/") == "https://127.0.0.1:9090/"
    try:
        normalize_target_url("file:///etc/passwd")
        raise AssertionError("Debió rechazar file://")
    except ValueError:
        pass
    assert is_loopback_host("127.0.0.1")
    assert is_loopback_host("localhost")
    assert not is_loopback_host("example.com")
    assert parse_args(["--vm", "https://127.0.0.1:9090"]) == (True, "https://127.0.0.1:9090")
    assert parse_args([]) == (False, DEFAULT_URL)
    print("VIEWER_SELF_TEST_OK")


def main() -> int:
    if "--self-test" in sys.argv:
        run_self_test()
        return 0
    vm_mode, target_url = parse_args(sys.argv[1:])
    return launch_viewer(target_url, vm_mode=vm_mode)


if __name__ == "__main__":
    sys.exit(main())
