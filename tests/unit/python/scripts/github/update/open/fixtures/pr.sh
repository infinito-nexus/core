#!/usr/bin/env bash
set -euo pipefail

changed="$(git status --porcelain -- "$@" | cut -c4- | LC_ALL=C sort | tr '\n' ' ')"
printf '%s|%s\n' "$*" "${changed}" >>"${PR_LOG}"
