/* SOVR Control — Cockpit Native SPA (Zero-reload navigation, strict CSP safe) */
(function () {
  "use strict";

  const TABS = ["overview", "zfs", "security", "network", "system"];
  const MODULE_DESC = {
    cockpit: "Consola web HTTPS en :9090 y plugins base",
    files: "Explorador web oficial de archivos (trixie-backports)",
    ui: "Kiosco gráfico ligero local (cage + WebKitGTK 6.0) con 'sovr ui'",
    "tfg-media": "WireGuard + aceleración VA-API + puertos 443/51820",
    "vmware-guest": "VMware Tools (open-vm-tools) para VMware Fusion/ESXi",
    "vbox-guest": "VirtualBox Guest Additions y resolución automática",
  };

  const state = {
    activeTab: "overview",
    adminAllowed: false,
    prevCpu: null,
    prevNet: null,
    prevNetTs: 0,
    histCpu: [],
    histRam: [],
    histNet: [],
    caPem: "",
    caGuideOs: "macos",
    timer: null,
    loadingTick: false,
    bootfs: "",
    rootSrc: "",
    hostname: "sovr-node",
    lynisWatcher: null,
  };

  function $(id) {
    return document.getElementById(id);
  }

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function stripAnsi(text) {
    return String(text == null ? "" : text)
      .replace(/\x1b\[(\d+)C/g, (_, n) => " ".repeat(Math.min(Math.max(1, Number(n) || 1), 8)))
      .replace(/\x1b\][^\x07]*(?:\x07|\x1b\\)/g, "")
      .replace(/\x1b\[[0-9;?]*[ -/]*[@-~]/g, "")
      .replace(/\x1b[@-Z\\-_]/g, "")
      .replace(/\r/g, "");
  }

  function toast(msg, kind) {
    const stack = $("toast-stack");
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function syncTheme() {
    let isDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    try {
      const parentHtml = window.parent && window.parent.document && window.parent.document.documentElement;
      if (parentHtml) {
        if (parentHtml.classList.contains("pf-v6-theme-dark")) isDark = true;
        else if (parentHtml.classList.contains("index-page")) isDark = false;
      }
    } catch (_) {
      /* fallback prefers-color-scheme */
    }
    document.documentElement.classList.toggle("dark", isDark);
  }

  function watchParentTheme() {
    syncTheme();
    try {
      const parentHtml = window.parent && window.parent.document && window.parent.document.documentElement;
      if (parentHtml && typeof MutationObserver !== "undefined") {
        new MutationObserver(syncTheme).observe(parentHtml, { attributes: true, attributeFilter: ["class"] });
      }
    } catch (_) {
      /* ignored */
    }
  }

  function setTab(tab, pushHash) {
    if (!TABS.includes(tab)) tab = "overview";
    state.activeTab = tab;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const active = b.dataset.tab === tab;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === "view-" + tab);
    });
    if (pushHash !== false) {
      history.replaceState(null, "", "#" + tab);
    }
    if (tab === "overview") tickTelemetry();
    else if (tab === "zfs") loadZfs();
    else if (tab === "security") loadSecurity();
    else if (tab === "network") loadNetwork();
    else if (tab === "system") loadSystem();
  }

  function runCmd(args, opts) {
    const o = Object.assign({ err: "message" }, opts || {});
    return cockpit.spawn(args, o);
  }

  function runRoot(args, opts) {
    return runCmd(args, Object.assign({ superuser: "require" }, opts || {}));
  }

  function openModal(title, bodyEl, footButtons) {
    $("modal-title").textContent = title;
    const body = $("modal-body");
    body.innerHTML = "";
    body.appendChild(bodyEl);
    const foot = $("modal-foot");
    foot.innerHTML = "";
    (footButtons || []).forEach((cfg) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn " + (cfg.cls || "btn-ghost");
      btn.textContent = cfg.label;
      btn.addEventListener("click", cfg.onClick);
      foot.appendChild(btn);
    });
    $("modal-backdrop").hidden = false;
  }

  function closeModal() {
    $("modal-backdrop").hidden = true;
  }

  function confirmDialog(title, text, dangerCls, onConfirm) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = text;
    openModal(title, p, [
      { label: "Cancelar", cls: "btn-ghost", onClick: closeModal },
      {
        label: "Confirmar",
        cls: dangerCls || "btn-primary",
        onClick: () => {
          closeModal();
          onConfirm();
        },
      },
    ]);
  }

  function runStreamingModal(title, args, onDone) {
    const wrap = document.createElement("div");
    const pre = document.createElement("pre");
    pre.className = "log-pre";
    pre.textContent = "$ " + args.join(" ") + "\n\n";
    wrap.appendChild(pre);

    const closeBtnCfg = { label: "Cerrar", cls: "btn-primary", onClick: closeModal };
    openModal(title, wrap, [closeBtnCfg]);
    const modalBtn = $("modal-foot").querySelector("button");
    if (modalBtn) modalBtn.disabled = true;

    const proc = cockpit.spawn(args, { superuser: "require", err: "out" });
    proc.stream((data) => {
      pre.textContent += stripAnsi(data);
      pre.scrollTop = pre.scrollHeight;
    });
    proc.done(() => {
      pre.textContent += "\n[OK] Proceso completado.\n";
      pre.scrollTop = pre.scrollHeight;
      if (modalBtn) modalBtn.disabled = false;
      toast("Operación completada", "ok");
      if (onDone) onDone(true);
    });
    proc.fail((err) => {
      pre.textContent += "\n[ERROR] " + (err && err.message ? err.message : String(err)) + "\n";
      pre.scrollTop = pre.scrollHeight;
      if (modalBtn) modalBtn.disabled = false;
      toast("Operación finalizada con error", "err");
      if (onDone) onDone(false);
    });
  }

  function pushHist(arr, val) {
    arr.push(val);
    if (arr.length > 28) arr.shift();
  }

  function renderSpark(svgEl, values, maxVal, color) {
    if (!svgEl) return;
    const w = 240;
    const h = Number(svgEl.getAttribute("viewBox").split(" ")[3]) || 44;
    const vals = values.length > 1 ? values : [0, values[0] || 0];
    const ceil = Math.max(maxVal || 100, ...vals, 1);
    const pts = vals.map((v, i) => {
      const x = (i / (vals.length - 1)) * w;
      const y = h - 4 - (Math.min(v, ceil) / ceil) * (h - 8);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const area = `0,${h} ${pts.join(" ")} ${w},${h}`;
    svgEl.innerHTML =
      `<polygon points="${area}" fill="${color}" fill-opacity="0.14"></polygon>` +
      `<polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"></polyline>`;
  }

  function parseSections(raw) {
    const out = {};
    let cur = null;
    raw.split("\n").forEach((line) => {
      if (line.startsWith("===SOVR:") && line.endsWith("===")) {
        cur = line.slice(8, -3);
        out[cur] = [];
      } else if (cur) {
        out[cur].push(line);
      }
    });
    return out;
  }

  function fmtBytes(bytes) {
    const b = Number(bytes) || 0;
    if (b >= 1099511627776) return (b / 1099511627776).toFixed(2) + " TiB";
    if (b >= 1073741824) return (b / 1073741824).toFixed(1) + " GiB";
    if (b >= 1048576) return (b / 1048576).toFixed(0) + " MiB";
    return Math.round(b / 1024) + " KiB";
  }

  function fmtUptime(secs) {
    const s = Math.floor(Number(secs) || 0);
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (d > 0) return `${d}d ${h}h ${m}m`;
    if (h > 0) return `${h}h ${m}m`;
    return `${m}m`;
  }

  function tickTelemetry() {
    if (state.loadingTick || state.activeTab !== "overview" || document.hidden) return;
    state.loadingTick = true;

    const script = [
      "echo '===SOVR:HOST==='; hostname; uname -r; cat /proc/uptime; cat /proc/loadavg",
      "echo '===SOVR:OS==='; grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release 2>/dev/null || true",
      "echo '===SOVR:CPU==='; head -n 1 /proc/stat",
      "echo '===SOVR:MEM==='; grep -E '^(MemTotal|MemAvailable):' /proc/meminfo",
      "echo '===SOVR:ARC==='; awk '/^size[ \\t]/{print $3}' /proc/spl/kstat/zfs/arcstats 2>/dev/null || echo 0",
      "echo '===SOVR:NET==='; tail -n +3 /proc/net/dev",
      "echo '===SOVR:ZFS==='; findmnt -n -o SOURCE / 2>/dev/null || true; zpool list -H -p -o name,size,alloc,free,cap,health zroot 2>/dev/null || true; zfs get -H -o value encryption zroot 2>/dev/null || true",
      "echo '===SOVR:NTP==='; chronyc tracking 2>/dev/null | grep -E '^(Reference ID|Leap status)' || true",
      "echo '===SOVR:SVC==='; for u in NetworkManager nftables fail2ban apparmor auditd usbguard chrony cockpit.socket; do echo \"$u $(systemctl is-active $u 2>/dev/null || echo inactive)\"; done",
      "echo '===SOVR:TFG==='; dpkg -s wireguard-tools >/dev/null 2>&1 && echo tfg_installed || echo tfg_pending; podman ps -q 2>/dev/null | wc -l",
    ].join("\n");

    runCmd(["sh", "-c", script], { superuser: "try" })
      .done((raw) => {
        const sec = parseSections(raw);
        const hostLines = sec.HOST || [];
        const hostname = (hostLines[0] || "sovr-node").trim();
        const kernel = (hostLines[1] || "").trim();
        const upSec = (hostLines[2] || "0").split(/\s+/)[0];
        const loadStr = (hostLines[3] || "").split(/\s+/).slice(0, 3).join(" ");
        state.hostname = hostname;

        let verId = "1.1";
        (sec.OS || []).forEach((l) => {
          if (l.startsWith("VERSION_ID=")) verId = l.split("=")[1].replace(/"/g, "");
        });
        $("hdr-version").textContent = "v" + verId;
        $("ov-hostname").textContent = hostname;

        // CPU %
        const cpuParts = ((sec.CPU || [])[0] || "").trim().split(/\s+/).slice(1).map(Number);
        if (cpuParts.length >= 4) {
          const idle = cpuParts[3] + (cpuParts[4] || 0);
          const total = cpuParts.reduce((a, b) => a + b, 0);
          let pct = 0;
          if (state.prevCpu) {
            const dTot = total - state.prevCpu.total;
            const dIdl = idle - state.prevCpu.idle;
            pct = dTot > 0 ? Math.max(0, Math.min(100, Math.round(((dTot - dIdl) / dTot) * 100))) : 0;
          }
          state.prevCpu = { idle, total };
          pushHist(state.histCpu, pct);
          $("m-cpu-val").textContent = pct + "%";
          $("m-cpu-sub").textContent = "Load avg: " + (loadStr || "—");
          renderSpark($("spark-cpu"), state.histCpu, 100, "#38BDF8");
        }

        // MEM + ARC
        let memTotKb = 0;
        let memAvailKb = 0;
        (sec.MEM || []).forEach((l) => {
          if (l.startsWith("MemTotal:")) memTotKb = Number(l.split(/\s+/)[1]) || 0;
          if (l.startsWith("MemAvailable:")) memAvailKb = Number(l.split(/\s+/)[1]) || 0;
        });
        const memUsedKb = Math.max(0, memTotKb - memAvailKb);
        const memPct = memTotKb > 0 ? Math.round((memUsedKb / memTotKb) * 100) : 0;
        const arcMb = Math.round((Number((sec.ARC || [])[0] || 0)) / 1048576);
        pushHist(state.histRam, memPct);
        $("m-ram-val").textContent = memPct + "%";
        $("m-ram-sub").textContent = `${Math.round(memUsedKb / 1024)} MiB / ${Math.round(memTotKb / 1024)} MiB · ARC ${arcMb} MiB`;
        $("bar-ram").style.width = memPct + "%";
        renderSpark($("spark-ram"), state.histRam, 100, "#0066CC");

        // NET
        let rxSum = 0;
        let txSum = 0;
        (sec.NET || []).forEach((l) => {
          const idx = l.indexOf(":");
          if (idx === -1) return;
          const iface = l.slice(0, idx).trim();
          if (iface === "lo" || iface.startsWith("veth")) return;
          const nums = l.slice(idx + 1).trim().split(/\s+/).map(Number);
          rxSum += nums[0] || 0;
          txSum += nums[8] || 0;
        });
        const now = Date.now();
        let rxKbs = 0;
        let txKbs = 0;
        if (state.prevNet && now > state.prevNetTs) {
          const dt = (now - state.prevNetTs) / 1000;
          rxKbs = Math.max(0, (rxSum - state.prevNet.rx) / 1024 / dt);
          txKbs = Math.max(0, (txSum - state.prevNet.tx) / 1024 / dt);
        }
        state.prevNet = { rx: rxSum, tx: txSum };
        state.prevNetTs = now;
        const totKbs = rxKbs + txKbs;
        pushHist(state.histNet, totKbs);
        const fmtRate = (k) => (k >= 1024 ? (k / 1024).toFixed(1) + " MB/s" : Math.round(k) + " KB/s");
        $("m-net-val").textContent = fmtRate(totKbs);
        $("m-net-sub").textContent = `↓ ${fmtRate(rxKbs)} · ↑ ${fmtRate(txKbs)}`;
        renderSpark($("spark-net"), state.histNet, Math.max(100, ...state.histNet), "#10B981");

        // ZFS + BE
        const zLines = sec.ZFS || [];
        const rootSrc = (zLines[0] || "").trim();
        state.rootSrc = rootSrc;
        const beShort = rootSrc.startsWith("zroot/ROOT/") ? rootSrc.slice(11) : rootSrc || "Live";
        $("hdr-be-pill").textContent = "BE: " + beShort;
        $("hdr-sub").textContent = `${hostname}.local · ${kernel}`;

        const zRow = (zLines[1] || "").trim().split(/\s+/);
        const zEnc = (zLines[2] || "off").trim();
        if (zRow.length >= 6) {
          const cap = Number(zRow[4]) || 0;
          $("m-zfs-val").textContent = cap + "%";
          $("m-zfs-sub").textContent = `${fmtBytes(zRow[2])} usado / ${fmtBytes(zRow[3])} libre`;
          $("bar-zfs").style.width = cap + "%";
          $("m-zfs-foot").textContent = `Salud: ${zRow[5]} · Cifrado: ${zEnc !== "off" && zEnc !== "-" ? zEnc : "estándar"}`;
        } else {
          $("m-zfs-val").textContent = "Live";
          $("m-zfs-sub").textContent = "Sin pool zroot activo";
          $("m-zfs-foot").textContent = "Ejecuta sudo sovr install";
        }

        // NTP & hero
        const ntpStr = (sec.NTP || []).find((l) => l.startsWith("Leap status")) || "";
        const ntpStatus = ntpStr.includes("Normal") ? "chrony sincronizado" : "chrony";
        $("ov-meta").textContent = `Kernel ${kernel} · Uptime ${fmtUptime(upSec)} · ${ntpStatus}`;

        const badges = [
          { txt: "Entorno " + beShort, cls: "cyan" },
          { txt: zEnc && zEnc !== "off" && zEnc !== "-" ? "ZFS " + zEnc : "ZFS estándar", cls: zEnc && zEnc !== "off" ? "ok" : "" },
          { txt: hostname + ".local", cls: "" },
        ];
        $("ov-badges").innerHTML = badges
          .map((b) => `<span class="badge ${esc(b.cls)}">${esc(b.txt)}</span>`)
          .join("");

        // Services
        const svcHtml = (sec.SVC || [])
          .filter(Boolean)
          .map((l) => {
            const [name, st] = l.trim().split(/\s+/);
            const ok = st === "active";
            return `<div class="svc-item"><span><span class="dot ${ok ? "ok" : "bad"}"></span>${esc(name)}</span><span class="muted">${esc(st || "off")}</span></div>`;
          })
          .join("");
        $("ov-services").innerHTML = svcHtml;

        const tfgLines = sec.TFG || [];
        const tfgInst = (tfgLines[0] || "").trim() === "tfg_installed";
        const podCnt = (tfgLines[1] || "0").trim();
        $("tfg-media-status").textContent = tfgInst
          ? `Base tfg-media lista · ${podCnt} contenedores`
          : "Listo para Fase 3 (Podman Quadlets)";
      })
      .always(() => {
        state.loadingTick = false;
      });
  }

  /* ==================== ZFS & A/B ==================== */
  function loadZfs() {
    const cmd = [
      "echo '===SOVR:ROOTSRC==='; findmnt -n -o SOURCE / 2>/dev/null || true",
      "echo '===SOVR:BOOTFS==='; zpool get -H -o value bootfs zroot 2>/dev/null || true",
      "echo '===SOVR:BE==='; zfs list -H -d 1 -o name,used,creation zroot/ROOT 2>/dev/null | grep '^zroot/ROOT/' || true",
      "echo '===SOVR:DS==='; zfs list -H -o name,mountpoint,used,compressratio,encryption -r zroot/DATA 2>/dev/null | grep '^zroot/DATA/' || true",
      "echo '===SOVR:SNAP==='; zfs list -H -t snapshot -o name,used,creation -r zroot/DATA 2>/dev/null | grep '@backup-' || true",
    ].join("\n");

    runCmd(["sh", "-c", cmd], { superuser: "try" }).done((raw) => {
      const sec = parseSections(raw);
      const rootSrc = ((sec.ROOTSRC || [])[0] || "").trim();
      const bootfs = ((sec.BOOTFS || [])[0] || "").trim();
      state.rootSrc = rootSrc;
      state.bootfs = bootfs;

      const beRows = (sec.BE || []).filter(Boolean).map((line) => {
        const [name, used, creation] = line.split("\t");
        const shortName = name.replace(/^zroot\/ROOT\//, "");
        const isAct = name === rootSrc;
        const isBoot = name === bootfs;
        const flags = [
          isAct ? '<span class="badge ok">ACTIVO</span>' : "",
          isBoot ? '<span class="badge cyan">PRÓXIMO BOOT</span>' : "",
        ]
          .filter(Boolean)
          .join(" ");
        const actBtn = isBoot
          ? '<span class="muted">Predeterminado</span>'
          : `<button type="button" class="btn btn-sm btn-primary" data-be-activate="${esc(shortName)}">Activar</button>`;
        return `<tr><td><strong>${esc(shortName)}</strong></td><td>${esc(used)}</td><td>${esc(creation)}</td><td>${flags || "—"}</td><td>${actBtn}</td></tr>`;
      });
      $("zfs-be-tbody").innerHTML = beRows.length
        ? beRows.join("")
        : '<tr><td colspan="5" class="muted">Sin pool zroot activo (entorno Live).</td></tr>';

      const dsRows = (sec.DS || []).filter(Boolean).map((line) => {
        const [name, mp, used, ratio, enc] = line.split("\t");
        return `<tr><td>${esc(name.replace(/^zroot\/DATA\//, ""))}</td><td class="muted">${esc(mp)}</td><td>${esc(used)}</td><td>${esc(ratio)}</td><td>${esc(enc)}</td></tr>`;
      });
      $("zfs-ds-tbody").innerHTML = dsRows.length
        ? dsRows.join("")
        : '<tr><td colspan="5" class="muted">Sin datasets zroot/DATA.</td></tr>';

      const snapRows = (sec.SNAP || []).filter(Boolean).map((line) => {
        const [name, used, creation] = line.split("\t");
        return `<tr><td>${esc(name)}</td><td>${esc(used)}</td><td>${esc(creation)}</td></tr>`;
      });
      $("zfs-snap-tbody").innerHTML = snapRows.length
        ? snapRows.join("")
        : '<tr><td colspan="3" class="muted">Sin snapshots @backup-* aún.</td></tr>';
    });
  }

  /* ==================== SEGURIDAD (SOVR SHIELD) ==================== */
  function renderLynisReport(content) {
    if (!content) {
      $("lynis-score").textContent = "—";
      $("lynis-meta").textContent = "Sin informe aún o sin permisos. Pulsa «Ejecutar auditoría Lynis» o activa Acceso administrativo.";
      $("lynis-findings").innerHTML = '<div class="muted">Aún no hay informe Lynis legible.</div>';
      return;
    }
    let idx = 0;
    let tests = "—";
    let endTime = "—";
    const warns = [];
    const suggs = [];
    content.split("\n").forEach((l) => {
      if (l.startsWith("hardening_index=")) idx = Number(l.split("=")[1]) || 0;
      else if (l.startsWith("lynis_tests_done=")) tests = l.split("=")[1].trim();
      else if (l.startsWith("report_datetime_end=")) endTime = l.split("=")[1].trim();
      else if (l.startsWith("warning[]=")) warns.push(l.slice(10));
      else if (l.startsWith("suggestion[]=")) suggs.push(l.slice(13));
    });
    $("lynis-score").textContent = idx || "—";
    const ring = $("lynis-ring");
    const circ = 314.16;
    ring.style.strokeDashoffset = (circ * (1 - Math.min(100, idx) / 100)).toFixed(2);
    ring.style.stroke = idx >= 90 ? "var(--emerald)" : idx >= 75 ? "var(--cyan)" : "var(--amber)";
    $("lynis-meta").textContent = `Pruebas: ${tests} · Último escaneo: ${endTime} · ${warns.length} avisos · ${suggs.length} sugerencias`;

    const fHtml = []
      .concat(
        warns.map((w) => {
          const p = w.split("|");
          return `<div class="finding warn"><strong>[${esc(p[0])}]</strong> ${esc(p[1] || w)}</div>`;
        }),
        suggs.slice(0, 20).map((s) => {
          const p = s.split("|");
          return `<div class="finding"><strong>[${esc(p[0])}]</strong> ${esc(p[1] || s)}</div>`;
        })
      )
      .join("");
    $("lynis-findings").innerHTML = fHtml || '<div class="badge ok">Sin avisos pendientes</div>';
  }

  function startLynisWatcher() {
    if (state.lynisWatcher) {
      state.lynisWatcher.close();
      state.lynisWatcher = null;
    }
    const handle = cockpit.file("/var/log/lynis-report.dat", { superuser: "try" });
    handle.watch((content) => {
      renderLynisReport(content);
    });
    state.lynisWatcher = handle;
  }

  function loadSecurity() {
    startLynisWatcher();

    const secCmd = [
      "echo '===SOVR:STACK==='",
      "systemctl is-active nftables 2>/dev/null || echo inactive",
      "systemctl is-active fail2ban 2>/dev/null || echo inactive",
      "systemctl is-active apparmor 2>/dev/null || echo inactive",
      "systemctl is-active auditd 2>/dev/null || echo inactive",
      "systemctl is-active usbguard 2>/dev/null || echo inactive",
      "[ -f /var/lib/aide/aide.db ] && echo aide_ok || echo aide_missing",
      "[ -f /etc/ssh/sshd_config.d/95-sovr-keyonly.conf ] && echo ssh_keyonly || echo ssh_pass",
      "grep -q 'SOVR-2FA' /etc/pam.d/cockpit /etc/pam.d/sshd 2>/dev/null && echo tfa_on || echo tfa_off",
      "[ -f /etc/systemd/resolved.conf.d/90-sovr-dot.conf ] && systemctl is-active --quiet systemd-resolved 2>/dev/null && echo dot_on || echo dot_off",
      "cat /var/lib/sovr/aide-last-check.json 2>/dev/null | tr '\\n' ' ' || true",
      "echo ''",
      "echo '===SOVR:NFT==='; nft list chain inet sovr_filter input 2>/dev/null | grep -E 'dport|policy' || true",
      "echo '===SOVR:F2B==='; for j in sshd cockpit; do fail2ban-client status \"$j\" 2>/dev/null | grep -E '(Status for|Currently banned|Banned IP list)' || true; done",
      "echo '===SOVR:USB==='; usbguard list-devices 2>/dev/null || true",
    ].join("\n");

    runCmd(["sh", "-c", secCmd], { superuser: "try" }).done((raw) => {
      const sec = parseSections(raw);
      const st = sec.STACK || [];
      const [nftSt, f2bSt, aaSt, audSt, usbSt, aideSt, sshMode, tfaSt, dotSt] = st.map((x) => (x || "").trim());
      let aideLabel = aideSt === "aide_ok" ? "AIDE DB OK" : "AIDE sin DB";
      const aideJsonLine = st.slice(9).join(" ").trim();
      if (aideJsonLine.startsWith("{")) {
        try {
          const aj = JSON.parse(aideJsonLine);
          if (aj.status === "clean") aideLabel = "AIDE limpio";
          else if (aj.status === "changes") aideLabel = "AIDE cambios";
        } catch (_) {
          /* ignore */
        }
      }
      const pills = [
        { lbl: "nftables", ok: nftSt === "active" },
        { lbl: "Fail2Ban", ok: f2bSt === "active" },
        { lbl: "AppArmor", ok: aaSt === "active" },
        { lbl: "auditd", ok: audSt === "active" },
        { lbl: "USBGuard", ok: usbSt === "active" },
        { lbl: aideLabel, ok: aideSt === "aide_ok" && aideLabel !== "AIDE cambios" },
        { lbl: tfaSt === "tfa_on" ? "2FA TOTP" : "2FA opcional", ok: tfaSt === "tfa_on" },
        { lbl: dotSt === "dot_on" ? "DNS DoT" : "DNS estándar", ok: dotSt === "dot_on" },
      ];
      $("sec-stack-pills").innerHTML = pills
        .map((p) => `<span class="badge ${p.ok ? "ok" : "warn"}">${esc(p.lbl)}</span>`)
        .join("");

      const ports = (sec.NFT || [])
        .map((l) => {
          const m = l.match(/(tcp|udp)\s+dport\s+(\d+)/);
          return m ? `${m[1].toUpperCase()} ${m[2]}` : null;
        })
        .filter(Boolean);
      const isKeyOnly = sshMode === "ssh_keyonly";
      $("btn-ssh-toggle").textContent = isKeyOnly ? "Permitir contraseña SSH" : "Activar SSH solo-clave";
      $("btn-ssh-toggle").dataset.nextMode = isKeyOnly ? "off" : "on";

      $("sec-net-posture").innerHTML = [
        { k: "Cortafuegos nftables", v: `${nftSt} (DROP · abiertos: ${ports.join(", ") || "ninguno"})` },
        { k: "Modo OpenSSH", v: isKeyOnly ? "Solo clave pública (key-only)" : "Clave + contraseña" },
        { k: "Fail2Ban (sshd + cockpit)", v: f2bSt },
      ]
        .map((r) => `<div class="kv-row"><span class="kv-key">${esc(r.k)}</span><span class="kv-val">${esc(r.v)}</span></div>`)
        .join("");

      // Fail2Ban banned IPs parsing
      const bans = [];
      let curJail = "";
      (sec.F2B || []).forEach((l) => {
        const jm = l.match(/Status for the jail:\s*(\S+)/);
        if (jm) curJail = jm[1];
        const bm = l.match(/Banned IP list:\s*(.*)$/);
        if (bm && bm[1].trim()) {
          bm[1].trim().split(/\s+/).forEach((ip) => bans.push({ jail: curJail, ip }));
        }
      });
      $("sec-f2b-bans").innerHTML = bans.length
        ? bans
            .map(
              (b) =>
                `<div class="kv-row"><span>${esc(b.jail)} · <code>${esc(b.ip)}</code></span><button type="button" class="btn btn-sm btn-ghost" data-unban-jail="${esc(b.jail)}" data-unban-ip="${esc(b.ip)}">Desbanear</button></div>`
            )
            .join("")
        : '<div class="muted" style="margin-top:0.4rem">Sin IPs bloqueadas actualmente en sshd ni cockpit.</div>';

      // USBGuard table
      const usbRows = (sec.USB || [])
        .filter((l) => /^\d+:\s+(allow|block|reject)/.test(l))
        .map((l) => {
          const m = l.match(/^(\d+):\s+(\S+)\s+id\s+(\S+).*?name\s+"([^"]*)"/);
          const id = m ? m[1] : "?";
          const target = m ? m[2] : "?";
          const vidpid = m ? m[3] : "";
          const name = m ? m[4] || vidpid : l;
          const isAllow = target === "allow";
          const badge = `<span class="badge ${isAllow ? "ok" : "warn"}">${esc(target)}</span>`;
          const act = isAllow
            ? `<button type="button" class="btn btn-sm btn-warn" data-usb-block="${esc(id)}">Bloquear</button>`
            : `<button type="button" class="btn btn-sm btn-primary" data-usb-allow="${esc(id)}">Permitir (fijo)</button>`;
          return `<tr><td>${esc(id)}</td><td>${badge}</td><td><strong>${esc(name)}</strong> <span class="muted">${esc(vidpid)}</span></td><td>${act}</td></tr>`;
        });
      $("usb-tbody").innerHTML = usbRows.length
        ? usbRows.join("")
        : '<tr><td colspan="4" class="muted">USBGuard sin dispositivos o sin Acceso administrativo.</td></tr>';
    });
  }

  /* ==================== RED Y CA ==================== */
  function renderCaGuide() {
    const h = state.hostname || "sovr-node";
    const guides = {
      macos: `# En el Mac donde abres Safari / Chrome:\nsudo security add-trusted-cert -d -r trustRoot \\\n  -k /Library/Keychains/System.keychain ~/Downloads/sovr-local-ca.crt\n# Luego entra en: https://${h}.local:9090`,
      linux: `# En clientes Debian / Ubuntu / Fedora:\nsudo cp ~/Downloads/sovr-local-ca.crt /usr/local/share/ca-certificates/\nsudo update-ca-certificates`,
      windows: `# 1. Descarga sovr-local-ca.crt con el botón superior.\n# 2. Doble clic -> Instalar certificado -> Equipo local.\n# 3. Colocar en "Entidades de certificación raíz de confianza".`,
      ios: `# 1. Abre esta página en Safari desde el iPhone/iPad y pulsa "Descargar .crt".\n# 2. Ajustes -> Perfil descargado -> Instalar.\n# 3. Ajustes -> General -> Información -> Certificados de confianza -> Activar SOVR Node Local CA.`,
    };
    $("ca-guide").textContent = guides[state.caGuideOs] || guides.macos;
  }

  function loadNetwork() {
    renderCaGuide();
    const netCmd = [
      "echo '===SOVR:IP==='; ip -j -4 addr show scope global 2>/dev/null || echo '[]'",
      "echo '===SOVR:GW==='; ip -4 route show default 2>/dev/null | head -n 1 || true",
      "echo '===SOVR:DNS==='; grep '^nameserver' /etc/resolv.conf 2>/dev/null | awk '{print $2}' | tr '\\n' ' ' || true",
      "echo ''",
    ].join("\n");

    runCmd(["sh", "-c", netCmd], { superuser: "try" }).done((raw) => {
      const sec = parseSections(raw);
      const rows = [{ k: "mDNS / Hostname local", v: `${state.hostname || "sovr-node"}.local` }];
      try {
        const ifaces = JSON.parse((sec.IP || []).join("") || "[]");
        ifaces.forEach((iface) => {
          const addrs = (iface.addr_info || []).map((a) => `${a.local}/${a.prefixlen}`).join(", ");
          rows.push({ k: `Interfaz ${iface.ifname} (${iface.operstate})`, v: addrs || "sin IP" });
        });
      } catch (_) {
        rows.push({ k: "Interfaces IPv4", v: "no disponible" });
      }
      const gw = ((sec.GW || [])[0] || "").trim();
      const dns = ((sec.DNS || [])[0] || "").trim();
      rows.push({ k: "Puerta de enlace", v: gw || "—" });
      rows.push({ k: "Servidores DNS", v: dns || "—" });
      $("net-ifaces").innerHTML = rows
        .map((r) => `<div class="kv-row"><span class="kv-key">${esc(r.k)}</span><span class="kv-val">${esc(r.v)}</span></div>`)
        .join("");
    });

    cockpit
      .file("/etc/sovr/pki/sovr-local-ca.crt")
      .read()
      .done((pem) => {
        state.caPem = pem || "";
        $("ca-status").innerHTML = state.caPem
          ? '<span class="badge ok">CA local activa</span> Lista para descargar en <code>sovr-local-ca.crt</code>.'
          : '<span class="badge warn">Sin CA generada</span> Pulsa «Regenerar SAN» para crearla.';
      })
      .fail(() => {
        state.caPem = "";
        $("ca-status").innerHTML = '<span class="badge warn">No se encontró CA</span> Pulsa «Regenerar SAN» como administrador.';
      });
  }

  /* ==================== SISTEMA Y MÓDULOS ==================== */
  function loadSystem() {
    const sysCmd = [
      "echo '===SOVR:MODS==='; sovr modules list 2>/dev/null || true",
      "echo '===SOVR:CMODE==='; sovr cockpit-mode status 2>/dev/null || echo unknown",
      "echo '===SOVR:INFO==='; grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release 2>/dev/null || true",
      "echo \"KERNEL=$(uname -r)\"",
      "echo \"ARCH=$(uname -m)\"",
      "echo \"CPU=$(awk -F: '/model name/{gsub(/^ +/,\"\",$2); print $2; exit}' /proc/cpuinfo)\"",
      "echo \"VIRT=$(systemd-detect-virt 2>/dev/null || echo bare-metal)\"",
    ].join("\n");

    runCmd(["sh", "-c", sysCmd], { superuser: "try" }).done((raw) => {
      const sec = parseSections(raw);
      const modsHtml = (sec.MODS || [])
        .filter(Boolean)
        .map((l) => {
          const m = l.match(/^\s*\[(instalado|disponible)\]\s+(\S+)/);
          if (!m) return "";
          const installed = m[1] === "instalado";
          const name = m[2];
          const btn =
            name === "cockpit"
              ? '<span class="badge ok">Base web</span>'
              : installed
                ? `<button type="button" class="btn btn-sm btn-warn" data-mod-rm="${esc(name)}">Quitar</button>`
                : `<button type="button" class="btn btn-sm btn-primary" data-mod-add="${esc(name)}">Instalar</button>`;
          return `<div class="mod-row"><div><div class="mod-name">${esc(name)} <span class="badge ${installed ? "ok" : ""}">${esc(m[1])}</span></div><div class="mod-desc">${esc(MODULE_DESC[name] || "")}</div></div><div>${btn}</div></div>`;
        })
        .join("");
      $("sys-modules").innerHTML = modsHtml || '<div class="muted">Sin información de módulos.</div>';

      const cmode = ((sec.CMODE || [])[0] || "sovr").trim();
      $("cockpit-mode-desc").textContent =
        cmode === "sovr"
          ? "Modo actual: Menú limpio SOVR (SOVR Control + Archivos + Podman + Terminal)"
          : "Modo actual: Menú clásico completo (todas las pestañas de Cockpit visibles)";

      const infoRows = (sec.INFO || [])
        .filter(Boolean)
        .map((l) => {
          const idx = l.indexOf("=");
          if (idx === -1) return null;
          return { k: l.slice(0, idx), v: l.slice(idx + 1).replace(/"/g, "") };
        })
        .filter(Boolean);
      $("sys-info").innerHTML = infoRows
        .map((r) => `<div class="kv-row"><span class="kv-key">${esc(r.k)}</span><span class="kv-val">${esc(r.v)}</span></div>`)
        .join("");
    });
  }

  /* ==================== EVENTOS ==================== */
  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.addEventListener("click", () => setTab(b.dataset.tab));
    });

    document.body.addEventListener("click", (ev) => {
      const jumpTarget = ev.target.closest("[data-jump]");
      if (jumpTarget) {
        cockpit.jump(jumpTarget.dataset.jump, cockpit.transport.host);
        return;
      }
      const tabLink = ev.target.closest("[data-tab-link]");
      if (tabLink) {
        setTab(tabLink.dataset.tabLink);
        return;
      }
      const beAct = ev.target.closest("[data-be-activate]");
      if (beAct) {
        const name = beAct.dataset.beActivate;
        confirmDialog("Activar entorno A/B", `Se fijará zroot/ROOT/${name} como próximo entorno de arranque en ZFSBootMenu.`, "btn-primary", () => {
          runRoot(["sovr", "ab", "activate", name])
            .done(() => {
              toast(`Próximo arranque fijado en ${name}`, "ok");
              loadZfs();
            })
            .fail((e) => toast(e.message || "Error al activar BE", "err"));
        });
        return;
      }
      const usbAllow = ev.target.closest("[data-usb-allow]");
      if (usbAllow) {
        const id = usbAllow.dataset.usbAllow;
        runRoot(["sovr", "usb", "allow", id, "--permanent"])
          .done(() => {
            toast(`USB #${id} autorizado permanentemente`, "ok");
            loadSecurity();
          })
          .fail((e) => toast(e.message || "Error USBGuard", "err"));
        return;
      }
      const usbBlock = ev.target.closest("[data-usb-block]");
      if (usbBlock) {
        const id = usbBlock.dataset.usbBlock;
        runRoot(["sovr", "usb", "block", id, "--permanent"])
          .done(() => {
            toast(`USB #${id} bloqueado`, "ok");
            loadSecurity();
          })
          .fail((e) => toast(e.message || "Error USBGuard", "err"));
        return;
      }
      const unbanBtn = ev.target.closest("[data-unban-ip]");
      if (unbanBtn) {
        const { unbanJail, unbanIp } = unbanBtn.dataset;
        runRoot(["fail2ban-client", "set", unbanJail, "unbanip", unbanIp])
          .done(() => {
            toast(`IP ${unbanIp} desbaneada de ${unbanJail}`, "ok");
            loadSecurity();
          })
          .fail((e) => toast(e.message || "Error Fail2Ban", "err"));
        return;
      }
      const modAdd = ev.target.closest("[data-mod-add]");
      if (modAdd) {
        const m = modAdd.dataset.modAdd;
        runStreamingModal(`Instalando módulo '${m}'`, ["sovr", "modules", "install", m], () => loadSystem());
        return;
      }
      const modRm = ev.target.closest("[data-mod-rm]");
      if (modRm) {
        const m = modRm.dataset.modRm;
        confirmDialog(`Quitar módulo '${m}'`, `Se desinstalará el módulo '${m}' de SOVR Node OS.`, "btn-warn", () => {
          runStreamingModal(`Quitando módulo '${m}'`, ["sovr", "modules", "remove", m], () => loadSystem());
        });
      }
    });

    $("btn-ov-refresh").addEventListener("click", tickTelemetry);
    $("btn-ov-update").addEventListener("click", () => {
      confirmDialog("Actualización segura (sovr update)", "Se creará un snapshot ZFS previo automático y se ejecutarán las actualizaciones APT.", "btn-primary", () => {
        runStreamingModal("Actualización segura SOVR", ["sovr", "update"], tickTelemetry);
      });
    });
    $("btn-ov-reboot").addEventListener("click", () => {
      confirmDialog("Reiniciar servidor", "¿Reiniciar SOVR Node OS ahora?", "btn-warn", () => {
        runRoot(["systemctl", "reboot"]).fail((e) => toast(e.message || "No se pudo reiniciar", "err"));
      });
    });
    $("btn-ov-poweroff").addEventListener("click", () => {
      confirmDialog("Apagar servidor", "¿Apagar completamente SOVR Node OS?", "btn-danger", () => {
        runRoot(["systemctl", "poweroff"]).fail((e) => toast(e.message || "No se pudo apagar", "err"));
      });
    });

    $("btn-zfs-refresh").addEventListener("click", loadZfs);
    $("btn-be-clone").addEventListener("click", () => {
      const box = document.createElement("div");
      const lbl = document.createElement("p");
      lbl.className = "muted";
      lbl.textContent = "Nombre del nuevo entorno (solo letras, números, '.' , '-' o '_'):";
      const inp = document.createElement("input");
      inp.className = "input";
      inp.value = "sovr-pre-" + new Date().toISOString().slice(0, 10).replace(/-/g, "");
      box.appendChild(lbl);
      box.appendChild(inp);
      openModal("Clonar entorno A/B", box, [
        { label: "Cancelar", cls: "btn-ghost", onClick: closeModal },
        {
          label: "Clonar",
          cls: "btn-primary",
          onClick: () => {
            const name = inp.value.trim();
            if (!name) return;
            closeModal();
            runStreamingModal(`Clonando ${name}`, ["sovr", "ab", "clone", name], () => loadZfs());
          },
        },
      ]);
      inp.focus();
    });
    $("btn-be-rollback").addEventListener("click", () => {
      confirmDialog("Rollback A ↔ B", "Se alternará el próximo arranque entre sovr-A y sovr-B.", "btn-warn", () => {
        runRoot(["sovr", "ab", "rollback"])
          .done(() => {
            toast("Rollback A ↔ B programado para el próximo reinicio", "ok");
            loadZfs();
          })
          .fail((e) => toast(e.message || "Error en rollback", "err"));
      });
    });
    $("btn-backup-create").addEventListener("click", () => {
      const tag = "manual-" + new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
      runRoot(["sovr", "backup", "create", tag])
        .done(() => {
          toast(`Snapshot backup-${tag} creado`, "ok");
          loadZfs();
        })
        .fail((e) => toast(e.message || "Error creando snapshot", "err"));
    });

    $("btn-sec-refresh").addEventListener("click", loadSecurity);
    $("btn-lynis-run").addEventListener("click", () => {
      runStreamingModal("Auditoría Lynis (SOVR-Security)", ["sovr", "security", "--audit"], () => loadSecurity());
    });
    const aideBtn = $("btn-aide-run");
    if (aideBtn) {
      aideBtn.addEventListener("click", () => {
        runStreamingModal("Verificación de integridad AIDE", ["sovr", "aide", "check"], () => loadSecurity());
      });
    }
    $("btn-ssh-toggle").addEventListener("click", () => {
      const nextMode = $("btn-ssh-toggle").dataset.nextMode || "on";
      runRoot(["sovr", "ssh", "key-only", nextMode])
        .done(() => {
          toast(`SSH key-only ${nextMode === "on" ? "activado" : "desactivado"}`, "ok");
          loadSecurity();
        })
        .fail((e) => toast(e.message || "No se pudo cambiar SSH", "err"));
    });
    $("btn-usb-reinit").addEventListener("click", () => {
      confirmDialog("Regenerar política USBGuard", "Se permitirá el hardware actualmente conectado más teclados/ratones/hubs HID, bloqueando el resto.", "btn-primary", () => {
        runRoot(["sovr", "usb", "init-policy"])
          .done(() => {
            toast("Política USBGuard regenerada", "ok");
            loadSecurity();
          })
          .fail((e) => toast(e.message || "Error USBGuard", "err"));
      });
    });

    $("btn-net-refresh").addEventListener("click", loadNetwork);
    document.querySelectorAll(".os-tab").forEach((b) => {
      b.addEventListener("click", () => {
        document.querySelectorAll(".os-tab").forEach((x) => x.classList.toggle("active", x === b));
        state.caGuideOs = b.dataset.os;
        renderCaGuide();
      });
    });
    $("btn-ca-download").addEventListener("click", () => {
      if (!state.caPem) {
        toast("No hay CA aún; pulsa «Regenerar SAN» primero.", "err");
        return;
      }
      const blob = new Blob([state.caPem], { type: "application/x-x509-ca-cert" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "sovr-local-ca.crt";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast("Descargando sovr-local-ca.crt", "ok");
    });
    $("btn-ca-regen").addEventListener("click", () => {
      runRoot(["sovr", "ca", "export", "/tmp/sovr-local-ca.crt"])
        .done(() => {
          toast("CA/Certificado Cockpit regenerado con tus IPs actuales", "ok");
          loadNetwork();
        })
        .fail((e) => toast(e.message || "Error regenerando CA", "err"));
    });

    $("btn-sys-refresh").addEventListener("click", loadSystem);
    $("btn-sys-update").addEventListener("click", () => {
      confirmDialog("Actualización segura (sovr update)", "Se creará un snapshot ZFS previo automático y se ejecutarán las actualizaciones APT.", "btn-primary", () => {
        runStreamingModal("Actualización segura SOVR", ["sovr", "update"], loadSystem);
      });
    });
    $("btn-mode-sovr").addEventListener("click", () => {
      runRoot(["sovr", "cockpit-mode", "sovr"])
        .done(() => {
          toast("Menú limpio SOVR activado (recarga la página F5 si el shell tarda en reflejarlo)", "ok");
          loadSystem();
        })
        .fail((e) => toast(e.message || "Error cambiando modo Cockpit", "err"));
    });
    $("btn-mode-classic").addEventListener("click", () => {
      runRoot(["sovr", "cockpit-mode", "classic"])
        .done(() => {
          toast("Menú clásico restaurado (recarga F5 si no refresca solo)", "ok");
          loadSystem();
        })
        .fail((e) => toast(e.message || "Error cambiando modo Cockpit", "err"));
    });

    $("modal-close").addEventListener("click", closeModal);
    $("modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("modal-backdrop") && !$("modal-foot").querySelector("button:disabled")) closeModal();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("modal-backdrop").hidden) closeModal();
      const tag = (e.target && e.target.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
      const num = Number(e.key);
      if (num >= 1 && num <= 5) setTab(TABS[num - 1]);
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && state.activeTab === "overview") tickTelemetry();
    });
  }

  function init() {
    watchParentTheme();
    bindEvents();

    const perm = cockpit.permission({ admin: true });
    const updatePerm = () => {
      const prev = state.adminAllowed;
      state.adminAllowed = !!perm.allowed;
      const pill = $("hdr-admin-pill");
      pill.textContent = state.adminAllowed ? "Admin activo" : "Acceso limitado";
      pill.className = "status-pill " + (state.adminAllowed ? "ok" : "warn");
      if (state.adminAllowed && !prev) {
        if (state.activeTab === "security") loadSecurity();
        else if (state.activeTab === "zfs") loadZfs();
        else if (state.activeTab === "network") loadNetwork();
        else if (state.activeTab === "system") loadSystem();
      }
    };
    perm.addEventListener("changed", updatePerm);
    updatePerm();

    const hashTab = (window.location.hash || "").replace("#", "");
    setTab(TABS.includes(hashTab) ? hashTab : "overview", false);
    state.timer = setInterval(tickTelemetry, 2500);
  }

  init();
})();
