#!/usr/bin/env bash
# Param:
#   $1                            git's helper action; only "get" answers
#   INFINITO_CUSTOM_ROLES_TOKEN   installation token of the run's GitHub App
set -euo pipefail

cat >/dev/null
[[ "${1:-}" == "get" ]] || exit 0
token="${INFINITO_CUSTOM_ROLES_TOKEN:?INFINITO_CUSTOM_ROLES_TOKEN must be set}" # nocheck: workflow-injected credential; a registry entry would let the .env generator write it to disk
printf 'username=x-access-token\npassword=%s\n' "${token}"
