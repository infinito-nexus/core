#!/usr/bin/env bash
printf 'python %s %s\n' "$PWD" "$*" >>"$STUB_LOG"
case "$3" in
read)
	if [[ ! -s "$STUB_SHA_FILE" ]]; then
		echo "[cache-pin] no cache pin at x; the declarer runs \`make cache-declare ref=<commit>\`" >&2
		exit 3
	fi
	cat "$STUB_SHA_FILE"
	;;
env) printf '%s\n' "$STUB_PIN_ENV" ;;
"$STUB_INIT_IMAGE_KEY") [[ "$2" == "$STUB_MIRROR_MODULE" ]] && echo "${STUB_MIRROR_IMAGE-$STUB_RESOLVED_INIT_IMAGE}" ;;
*) exec "$(dirname "$(readlink -f "$0")")/apply_infra.sh" "$@" ;;
esac
