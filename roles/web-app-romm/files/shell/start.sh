#!/usr/bin/env bash
set -euo pipefail

scripts="$(dirname "${BASH_SOURCE[0]}")"

cd /backend
alembic upgrade head
python3 "${scripts}/admin_account.py"
exec env -u ROMM_ADMIN_PASSWORD PYTHONPATH="${scripts}/services:${PYTHONPATH}" /init
