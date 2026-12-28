#!/usr/bin/env sh
# Param $1: name of the swarm service whose tasks run on this node.
# Param $2: account the console runs as.
# Param $3: path of the Matomo console in the container.
set -eu

service="${1:?service is required}"
account="${2:?account is required}"
console="${3:?console is required}"

tasks="$(container ps -q --filter "label=com.docker.swarm.service.name=$service" --filter status=running)"
: "${tasks:?no running task of $service on this node}"
printf '%s\n' "$tasks" | xargs -I{} container exec --user "$account" {} php "$console" core:clear-caches --no-ansi
