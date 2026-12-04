#!/usr/bin/env bash
printf 'python %s %s\n' "$PWD" "$*" >>"$STUB_LOG"
if [[ "$2" == cli.meta.cache && -z "$3" ]]; then
	mkdir -p "$(dirname "$INFINITO_CACHE_PACKAGE_FRONTEND_CONF")"
	echo "rendered map" >"$INFINITO_CACHE_PACKAGE_FRONTEND_CONF"
	exit 0
fi
case "$3" in
resolve) git rev-parse --verify --quiet "$4^{commit}" ;;
declare)
	mkdir -p "$(dirname "$INFINITO_CACHE_PIN_FILE")"
	echo "$4" >"$INFINITO_CACHE_PIN_FILE"
	;;
*) exec "$(dirname "$(readlink -f "$0")")/apply_infra.sh" "$@" ;;
esac
