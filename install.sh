#!/usr/bin/env bash
# CamLobe install: verifies the interpreter, installs nothing from the network,
# and leaves the workspace ready to run. It never starts the tool's commands.
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "error: python3 was not found on PATH; install Python 3.9 or newer" >&2
  exit 1
fi

if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "error: CamLobe needs Python 3.9 or newer (found $("$PY" -V 2>&1))" >&2
  exit 1
fi

echo "Checked $("$PY" -V 2>&1)"

# CamLobe has no third-party runtime dependencies. This is a no-op that keeps
# the conventional install step working, and it needs no network access.
if "$PY" -m pip --version >/dev/null 2>&1; then
  "$PY" -m pip install --quiet --disable-pip-version-check -r requirements.txt
  echo "Runtime dependencies: none (standard library only)"

  # Optional convenience: expose the `camlobe` console command. Built from the
  # local tree only, so it works offline; the tool runs fine without it.
  if "$PY" -c 'import setuptools' >/dev/null 2>&1; then
    if "$PY" -m pip install --quiet --disable-pip-version-check --no-index \
        --no-build-isolation -e . >/dev/null 2>&1; then
      echo "Installed the 'camlobe' console command (optional)"
    else
      echo "Skipped the optional console command; use: $PY camlobe.py --help"
    fi
  fi
else
  echo "pip not available; nothing to install (standard library only)"
fi

"$PY" -m py_compile camlobe.py
"$PY" -c 'import camlobe' >/dev/null
echo "Import self-check passed"

cat <<'MESSAGE'
Install complete.
  Try it:    python3 camlobe.py plot --segments examples/heart_cam.json
  Table:     python3 camlobe.py table --segments examples/heart_cam.json --step 5
  Editor:    python3 camlobe.py edit --segments examples/heart_cam.json
  Demo:      bash demo.sh
  Tests:     python3 -m pytest
MESSAGE
