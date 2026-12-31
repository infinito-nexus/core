#!/bin/sh
# nocheck: mirrored-unit-test - a real shell runs it in roles/sys-svc-compose/tests/integration/python/files/test_await_rules.py
# Param: 1 - how often it looks before it gives up
# Param: 2 - "open" where the rules let the pod call the API of the cluster, else "closed"
# Env: KUBERNETES_SERVICE_HOST KUBERNETES_SERVICE_PORT
set -u
METRICS_OF_NAMES=9153
answers() {
	nc -z -w 1 "$1" "$2"
}
names=
while read -r key value _; do
	if [ "$key" = nameserver ] && [ -z "$names" ]; then
		names=$value
	fi
done </etc/resolv.conf
left=$1
api=$2
api_as_ruled() {
	[ "$api" = open ] || ! answers "$KUBERNETES_SERVICE_HOST" "$KUBERNETES_SERVICE_PORT"
}
closed=0
while [ "$left" -gt 0 ]; do
	if answers "$names" 53 && ! answers "$names" "$METRICS_OF_NAMES" && api_as_ruled; then
		closed=$((closed + 1))
	else
		closed=0
	fi
	[ "$closed" -ge 3 ] && exit 0
	left=$((left - 1))
	sleep 1
done
echo "the network rules of this pod are not in force: the name service must answer on port 53 only and the API of the cluster must not" >&2
exit 1
