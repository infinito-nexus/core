#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/test_script.py
# Output: the database of the pod as SQL
set -euo pipefail

exec pg_dump --username "${POSTGRES_USER}" --dbname "${POSTGRES_DB}"
