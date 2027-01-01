#!/bin/sh
# Param: $1            one Redis command per line
# Param: REDIS_CONF    settings of the instance, with the login of the apps
# Param: OWN_ADDRESS   address of the instance inside its pod
# Param: REDIS_PORT    its port
set -u

REDISCLI_AUTH="$(sed -n 's/^user default on >\([^ ]*\) .*/\1/p' "${REDIS_CONF:?}")"
export REDISCLI_AUTH
printf '%s\n' "${1:?}" | redis-cli -h "${OWN_ADDRESS:?}" -p "${REDIS_PORT:?}" --raw
