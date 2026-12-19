#!/usr/bin/env bash
set -uo pipefail

STATE_DIR="/var/lib/sovr"
OUT_JSON="${STATE_DIR}/aide-last-check.json"
TMP_LOG="$(mktemp /run/sovr-aide-XXXXXX.log 2>/dev/null || mktemp /tmp/sovr-aide-XXXXXX.log)"
trap 'rm -f "$TMP_LOG"' EXIT

mkdir -p "$STATE_DIR"
chmod 0755 "$STATE_DIR"

if [ ! -f /var/lib/aide/aide.db ]; then
  python3 - "$OUT_JSON" <<'PY'
import datetime, json, sys
data = {
    "timestamp": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"),
    "exit_code": 2,
    "status": "error",
    "summary": "Base de datos /var/lib/aide/aide.db no encontrada. Ejecuta 'sudo sovr aide update'.",
}
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
PY
  chgrp adm "$OUT_JSON" 2>/dev/null || true
  chmod 0640 "$OUT_JSON" 2>/dev/null || true
  echo "[sovr-aide] ERROR: /var/lib/aide/aide.db no existe." >&2
  exit 0
fi

echo "[sovr-aide] Ejecutando verificación de integridad AIDE..."
rc=0
aide --check --config /etc/aide/aide.conf >"$TMP_LOG" 2>&1 || rc=$?

if [ "$rc" -eq 0 ]; then
  st="clean"
elif [ "$rc" -ge 1 ] && [ "$rc" -le 7 ]; then
  st="changes"
else
  st="error"
fi

python3 - "$OUT_JSON" "$TMP_LOG" "$rc" "$st" <<'PY'
import datetime, json, sys
out_path, log_path, rc_s, st = sys.argv[1:5]
try:
    lines = open(log_path, "r", encoding="utf-8", errors="ignore").read().splitlines()
except OSError:
    lines = []
tail = "\n".join(lines[-25:])
data = {
    "timestamp": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"),
    "exit_code": int(rc_s),
    "status": st,
    "summary": tail,
}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
PY

chgrp adm "$OUT_JSON" 2>/dev/null || true
chmod 0640 "$OUT_JSON" 2>/dev/null || true
tail -n 25 "$TMP_LOG"
echo "[sovr-aide] Estado: ${st} (código ${rc})."
exit 0
