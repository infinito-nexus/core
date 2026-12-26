#!/bin/sh
# Param: 1 - how often it looks before it gives up
# Env: KUBERNETES_SERVICE_HOST KUBERNETES_SERVICE_PORT
set -u
names=
while read -r key value _; do
	if [ "$key" = nameserver ] && [ -z "$names" ]; then
		names=$value
	fi
done </etc/resolv.conf
left=$1
closed=0
while [ "$left" -gt 0 ]; do
	if nc -z -w 1 "$names" 53 && ! nc -z -w 1 "$KUBERNETES_SERVICE_HOST" "$KUBERNETES_SERVICE_PORT"; then
		closed=$((closed + 1))
	else
		closed=0
	fi
	[ "$closed" -ge 3 ] && exit 0
	left=$((left - 1))
	sleep 1
done
echo "the network rules of this pod are not in force: the name service must answer and the API of the cluster must not" >&2
exit 1
