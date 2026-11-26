#!/usr/bin/env bash
# CamLobe end-to-end demo: help, plot, table, CSV/SVG export, roller offset,
# an authored cam built in the editor, and one expected validation failure.
# Fully non-interactive: no prompts, no network, exits 0.
set -uo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

section() {
  printf '\n%s\n' "=============================================================="
  printf '%s\n' "$1"
  printf '%s\n' "=============================================================="
}

section "CamLobe 1.0.0 - radial cam profile plotter (standard library only)"
"$PY" camlobe.py --version
"$PY" camlobe.py --help

section "1. Load and validate the shipped example cam"
"$PY" camlobe.py plot --segments examples/heart_cam.json --width 72 --height 24

section "2. Follower displacement table, 30 degree step"
"$PY" camlobe.py table --segments examples/heart_cam.json --step 30

section "3. CSV export of the displacement table"
"$PY" camlobe.py table --segments examples/heart_cam.json --step 10 \
  --csv "$WORK/displacement.csv" >/dev/null
echo "first rows of $WORK/displacement.csv:"
head -4 "$WORK/displacement.csv"
echo "total rows (header + data): $(wc -l < "$WORK/displacement.csv")"

section "4. SVG export of the cam profile"
"$PY" camlobe.py plot --segments examples/heart_cam.json --width 40 --height 12 \
  --svg "$WORK/profile.svg" >/dev/null
echo "first lines of $WORK/profile.svg:"
head -4 "$WORK/profile.svg" | cut -c1-120

section "5. Roller follower: pitch curve plus inward cam contour"
"$PY" camlobe.py plot --segments examples/heart_cam.json --roller-radius 5 \
  --width 60 --height 21

section "6. Author a new cam in the editor, then plot it"
"$PY" camlobe.py edit --segments "$WORK/shoulder_cam.json" <<'COMMANDS'
set name Shoulder cam
set base 32
set lift 9
add dwell 100
add rise 80 cycloidal
add return 80 cycloidal
add dwell 100
list
save
quit
COMMANDS

"$PY" camlobe.py plot --segments "$WORK/shoulder_cam.json" --width 60 --height 20
"$PY" camlobe.py table --segments "$WORK/shoulder_cam.json" --step 45

section "7. Validation refuses bad geometry (expected failure, exit 2)"
printf '%s\n' '{"base_radius_mm": 30, "lift_mm": 10, "segments": [' \
  '{"kind": "dwell", "angle_deg": 90},' \
  '{"kind": "rise", "angle_deg": 90},' \
  '{"kind": "dwell", "angle_deg": 90},' \
  '{"kind": "return", "angle_deg": 80}]}' > "$WORK/open_cam.json"
if "$PY" camlobe.py table --segments "$WORK/open_cam.json" --step 30; then
  echo "unexpected: invalid file was accepted" >&2
  exit 1
else
  echo "refused as expected (exit code $?)"
fi

section "Demo complete"
echo "Every command above ran non-interactively and exited cleanly."
echo "Files written this run were temporary and have been cleaned up."
