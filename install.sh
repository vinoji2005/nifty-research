#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -c 'import sys; sys.exit("Install Python 3.10 or newer.") if sys.version_info < (3, 10) else None'
python3 -m venv --without-pip .venv
echo 'Installed. Run bash run.sh and open http://127.0.0.1:8811.'
