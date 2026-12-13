#!/usr/bin/env bash
set -euo pipefail

THRESHOLD=15

for bat in /sys/class/power_supply/BAT*; do
  [ -d "$bat" ] || exit 0
  status=$(cat "${bat}/status" 2>/dev/null || echo "Unknown")
  capacity=$(cat "${bat}/capacity" 2>/dev/null || echo "100")

  if [ "$status" = "Discharging" ] && [ "$capacity" -le "$THRESHOLD" ]; then
    logger -t sovr-battery-guard "Batería crítica (${capacity}% descargando). Iniciando apagado ordenado del servidor."
    command -v podman >/dev/null 2>&1 && podman stop -a -t 10 || true
    command -v zpool >/dev/null 2>&1 && zpool sync || true
    systemctl poweroff
  fi
done
