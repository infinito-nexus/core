#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-hermes/tests/integration/python/files/shell/test_start_in_pod.py
# Env: HERMES_CONFIG_SEED - config the deploy rendered
# Env: HERMES_CONFIG_TARGET - where hermes reads it and may write it
# Env: HERMES_DASHBOARD - 1 starts the web page beside the gateway, unset where it is switched off
# Param: 1 - what the image runs before every start
# Param: 2 - how the image starts its web page
# Param: 3 - how the image starts anything else, followed by its arguments
set -euo pipefail

prepare=$1
webui=$2
shift 2

cp "$HERMES_CONFIG_SEED" "$HERMES_CONFIG_TARGET"
"$prepare"

stop() {
	jobs -pr | xargs -r kill -TERM || echo "one of the programs had just ended" >&2
}
trap stop TERM INT

if [ "${HERMES_DASHBOARD:-}" = 1 ]; then
	sh "$webui" &
fi
"$@" &

ended=0
wait -n || ended=$?
stop
wait
exit "$ended"
