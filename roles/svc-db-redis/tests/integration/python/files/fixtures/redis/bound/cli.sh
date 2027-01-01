#!/bin/sh
# Param: REAL_REDIS_CLI - path of the installed redis-cli
# Param: BIND_ADDRESS   - loopback address that stands for localhost on the host of this process
case " $* " in
  *" -h "*) exec "$REAL_REDIS_CLI" "$@" ;;
  *) exec "$REAL_REDIS_CLI" -h "$BIND_ADDRESS" "$@" ;;
esac
