#!/usr/bin/env bash
# Args: administration roles pull | administration roles list --paths
# Env:
#   ROLES_FAILING  the subcommand that fails, none for a working one
#   ROLES_LISTED   what list prints
set -euo pipefail

if [ "$3" = "${ROLES_FAILING:?}" ]; then
	exit 4
fi
if [ "$3" = list ]; then
	printf '%s' "${ROLES_LISTED}"
fi
