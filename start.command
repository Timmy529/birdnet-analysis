#!/bin/sh
# Double-click in Finder to start Roost on a Mac. The first time, it sets itself up in the .venv folder.
cd "$(dirname "$0")" || exit 1
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  echo "Roost needs Python 3.9 or newer: https://www.python.org/downloads/"
  exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "Setting up, this takes a minute..."
  python3 -m venv .venv || echo "(On Debian and Ubuntu: sudo apt install python3-venv)"
fi
run=.venv/bin/python
[ -x "$run" ] || run=python3
"$run" -c 'import paramiko' 2>/dev/null || "$run" -m pip install -q --disable-pip-version-check -r requirements.txt ||
  echo "SSH support could not be installed (offline?). Roost still reads nodes over the web; it tries again next time."
exec "$run" roost.py "$@"
