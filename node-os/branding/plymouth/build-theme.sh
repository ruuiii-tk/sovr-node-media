#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAW_BASE="${SCRIPT_DIR}/raw/50fps/frames"
INTRO_DIR="${RAW_BASE}/inicio"
OUTRO_DIR="${RAW_BASE}/final"
THEME_DIR="${SCRIPT_DIR}/theme"
PLYMOUTH_SCRIPT="${THEME_DIR}/sovr-node.script"

TARGET_W=1480
TARGET_H=468

if command -v ffmpeg >/dev/null 2>&1; then
  FFMPEG="$(command -v ffmpeg)"
elif [ -x "/Users/rui/.local/bin/ffmpeg" ]; then
  FFMPEG="/Users/rui/.local/bin/ffmpeg"
else
  echo "ERROR: ffmpeg no encontrado." >&2
  exit 1
fi

shopt -s nullglob
intro_files=( "${INTRO_DIR}"/*.png )
outro_files=( "${OUTRO_DIR}"/*.png )

if [ "${#intro_files[@]}" -eq 0 ] || [ "${#outro_files[@]}" -eq 0 ]; then
  echo "ERROR: Faltan PNGs en ${INTRO_DIR} (${#intro_files[@]}) o ${OUTRO_DIR} (${#outro_files[@]})." >&2
  exit 1
fi

rm -rf "${THEME_DIR}/intro" "${THEME_DIR}/outro"
mkdir -p "${THEME_DIR}/intro" "${THEME_DIR}/outro"

render_sequence() {
  local prefix="$1"
  local out_dir="$2"
  shift 2
  local files=( "$@" )
  local tmp_list
  tmp_list="$(mktemp)"
  for f in "${files[@]}"; do
    printf "file '%s'\nduration 1\n" "$f" >> "$tmp_list"
  done
  printf "file '%s'\n" "${files[${#files[@]}-1]}" >> "$tmp_list"

  "$FFMPEG" -hide_banner -loglevel error -y \
    -f concat -safe 0 -i "$tmp_list" \
    -vsync 0 -frames:v "${#files[@]}" \
    -vf "scale=${TARGET_W}:${TARGET_H}:flags=lanczos" \
    -pix_fmt gray -compression_level 9 \
    -start_number 0 \
    "${out_dir}/${prefix}-%d.png"

  rm -f "$tmp_list"
}

echo "Generando ${#intro_files[@]} frames de entrada (${TARGET_W}x${TARGET_H} gray)..."
render_sequence "intro" "${THEME_DIR}/intro" "${intro_files[@]}"

echo "Generando ${#outro_files[@]} frames de salida (${TARGET_W}x${TARGET_H} gray)..."
render_sequence "outro" "${THEME_DIR}/outro" "${outro_files[@]}"

if [ -f "${PLYMOUTH_SCRIPT}" ]; then
  INTRO_COUNT="${#intro_files[@]}" OUTRO_COUNT="${#outro_files[@]}" python3 - "${PLYMOUTH_SCRIPT}" <<'PY'
import os, re, sys
path = sys.argv[1]
txt = open(path, encoding="utf-8").read()
txt = re.sub(r'^INTRO_COUNT\s*=.*$', f'INTRO_COUNT = {os.environ["INTRO_COUNT"]};', txt, flags=re.M)
txt = re.sub(r'^OUTRO_COUNT\s*=.*$', f'OUTRO_COUNT = {os.environ["OUTRO_COUNT"]};', txt, flags=re.M)
open(path, "w", encoding="utf-8").write(txt)
PY
fi

echo "Tema generado: intro=${#intro_files[@]} frames, outro=${#outro_files[@]} frames."
du -sh "${THEME_DIR}"
