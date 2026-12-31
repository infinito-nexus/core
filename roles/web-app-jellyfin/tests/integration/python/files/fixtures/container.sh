#!/usr/bin/env bash
record() {
  local file="$1" IFS=$'\x1f'
  shift
  printf '%s\x1e' "$*" >> "${STUB_LOG}/${file}"
}
record argv container "$@"
if [ "$1" = "cp" ]; then
  exec cp -r "$2" "${STUB_CONFIG}/${3#*:/config/}"
fi
[ "$1" = "exec" ] || exit 0
shift
stdin=/dev/null
if [ "$1" = "-i" ]; then
  shift
  stdin="$(mktemp "${STUB_LOG}/stdin.XXXXXX")"
  cat > "${stdin}"
  record stdin "${@:2}" "$(cat "${stdin}")"
fi
shift
export TMPDIR="${STUB_CONTAINER_TMP}"
exec "${@//\/config\//${STUB_CONFIG}/}" < "${stdin}"
