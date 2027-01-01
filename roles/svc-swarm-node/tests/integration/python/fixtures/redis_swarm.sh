#!/bin/sh
# Param: $0 - `docker`, `container` or `resolve-container-id`
# Param: CALLS   - log of every call that changes something
# Param: WAITING - set when the master the Sentinels name has no data and waits
case "$(basename "$0") $*" in
  resolve-container-id*) echo "$2" ;;
  "docker node inspect"*) echo "down worker" ;;
  docker*) echo "docker $1 $2" >>"$CALLS" ;;
  "container inspect"*) [ "$4" != redis-sentinel-new-01 ] ;;
  *RESET*) echo "reset $2" >>"$CALLS" ;;
  *get-master-addr-by-name*) printf 'redis-wrk-01\n6379\n' ;;
  *"sh -s") [ -z "${WAITING}" ] && printf 'role:master\nslave0:ip=redis-wrk-02\n' ;;
  *MASTER*) printf 'ip\nredis-wrk-01\nnum-slaves\n1\nnum-other-sentinels\n1\n' ;;
esac
