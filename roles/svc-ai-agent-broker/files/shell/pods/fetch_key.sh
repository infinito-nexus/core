#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-ai-agent-broker/tests/integration/python/files/test_steps.py
# Param: 1 - address the broker hands the key and the config of this agent out at
# Param: 2 - file they are written into, one line each
# Param: 3 - how often it asks before it gives up
set -u
umask 077
left=$3
while [ "$left" -gt 0 ]; do
	if handed=$(wget -q -T 5 -O - "$1"); then
		printf '%s\n' "$handed" >"$2"
		exit
	fi
	left=$((left - 1))
	sleep 2
done
echo "the broker did not hand over the key and the config of this agent" >&2
exit 1
