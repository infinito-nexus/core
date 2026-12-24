#!/usr/bin/env bash
printf '%s\n' "$1" >> "${STUB_LOG}"
[ "$1" = "exec" ] || exit 1
shift
if [ "$1" = "-i" ]; then
  shift
else
  exec < /dev/null
fi
shift
exec "${@//\/tmp\/${EXT_NAME}./${STUB_CONTAINER_TMP}/${EXT_NAME}.}"
