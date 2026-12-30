#!/bin/sh
set -eu

rm -f "${BIND}" "${METRICS_BIND}"

exec "$@"
