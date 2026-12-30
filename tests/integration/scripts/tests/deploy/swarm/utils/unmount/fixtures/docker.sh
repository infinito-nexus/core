#!/usr/bin/env bash
set -euo pipefail

subcommand="$1"
shift
[ "${subcommand}" = exec ] || exit 0

interactive=false
while [ "$#" -gt 0 ]; do
	case "$1" in
	-i | --interactive) interactive=true ;;
	-e)
		export "${2?}"
		shift
		;;
	*) break ;;
	esac
	shift
done
shift

[ "${interactive}" = true ] || exec </dev/null
exec "$@"
