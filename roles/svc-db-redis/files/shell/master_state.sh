#!/bin/sh
# Param: REDIS_HA_CONF  - path of the writable main config in the data directory of Redis
# Param: REDIS_HA_PORT  - Redis port
# Param: REDIS_PASSWORD - password of the default user of this instance
#
# Returns: role and replicas of this instance; exit code 1 when it does not run or its first copy is unfinished
set -eu

[ ! -e "$(dirname "$REDIS_HA_CONF")/.infinito-ha-partial" ]
REDISCLI_AUTH="$REDIS_PASSWORD" exec redis-cli -p "$REDIS_HA_PORT" INFO replication
