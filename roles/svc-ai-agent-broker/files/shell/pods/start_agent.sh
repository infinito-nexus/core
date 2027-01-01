#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-ai-agent-broker/tests/integration/python/files/test_steps.py
# Param: 1 - file with the key in its first line and the config in its second
# Param: 2 - name of the variable the agent reads its key from
# Param: 3 - path the agent reads its config from
# Param: 4 - what the image starts, followed by its arguments
set -eu
{
	read -r key
	: "${key:?the broker handed over no key}"
	read -r config
	: "${config:?the broker handed over no config}"
} <"$1"
export "$2=$key"
mkdir -p "$(dirname "$3")"
printf '%s' "$config" >"$3"
unset key config
shift 3
exec "$@"
