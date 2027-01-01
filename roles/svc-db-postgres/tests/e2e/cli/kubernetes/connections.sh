#!/bin/sh
# Param: $1    port of the engine
# Param: $2... NAME=ID of each container on this server whose connections count
set -u

port="${1:?}"
shift

for entry in "$@"; do
	echo "sockets of ${entry%%=*}"
	pid="$(crictl inspect --output go-template --template '{{.info.pid}}' "${entry#*=}")" || continue
	nsenter --target "${pid}" --net ss -tanoiO
done
echo "tracked connections"
conntrack -L -p tcp --dport "${port}"
echo "counters of the tracking"
conntrack -S
