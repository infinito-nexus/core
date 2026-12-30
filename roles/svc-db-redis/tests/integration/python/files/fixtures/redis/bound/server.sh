#!/bin/sh
# Param: REAL_REDIS_SERVER - path of the installed redis-server
# Param: BIND_ADDRESS      - loopback address that stands for the host of this process
exec "$REAL_REDIS_SERVER" "$@" --bind "$BIND_ADDRESS"
