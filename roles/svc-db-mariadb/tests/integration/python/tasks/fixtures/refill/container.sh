#!/usr/bin/env bash
# Param: STUB_INSTANCES - directory of all instances, one per host id; service mariadb-<host id> answers on 127.0.0.<host id>
# Param: <instance>/volume - name of the docker volume the instance runs on
# Param: <instance>/gone - exists while there is no container
# Returns: <instance>/asked - the commands somebody tried to run in the container
# Param: $PPID - the script that asks for volumes; Ansible starts it below a directory named after the host
set -euo pipefail

asking_host() {
  tr '\0' '\n' <"/proc/${PPID}/cmdline" | sed -n 's#.*/remote-\([^/]*\)/.*#\1#p' | head -n 1
}

# Param: $1 - service or container name
healthy() {
  local instance="${STUB_INSTANCES}/${1##*mariadb-}"
  [ ! -e "${instance}/gone" ] && [ -e "${instance}/server-up" ] && [ -e "${instance}/datadir/.infinito-ha-ready" ]
}

case "$1 $2" in
  "exec "*)
    shift
    if [ "$1" = -i ]; then shift; fi
    test -n "$1"
    instance="${STUB_INSTANCES}/${1#mariadb-}"
    shift
    printf '%s\n' "$*" >> "${instance}/asked"
    if [ -e "${instance}/gone" ]; then exit 1; fi
    export STUB_DATADIR="${instance}/datadir" STUB_LOG="${instance}/calls.log"
    if [ "$1" = mariadb ]; then set -- "${instance}/bin/mariadb" "${@:2}"; fi
    command=("${@//\/var\/lib\/mysql/${instance}/datadir}")
    exec "${command[@]//\/\/mariadb-/\/\/127.0.0.}"
    ;;
  "service inspect") echo completed ;;
  "service ps")
    if healthy "$3"; then echo "Running 5 seconds ago"; else echo "Starting 5 seconds ago"; fi
    ;;
  "service ls")
    for instance in "${STUB_INSTANCES}"/*/; do
      service="mariadb_mariadb-$(basename "$instance")"
      if healthy "$service"; then replicas=1/1; else replicas=0/1; fi
      case "$*" in
        *Replicas*) echo "${service} ${replicas}" ;;
        *) echo "$service" ;;
      esac
    done
    ;;
  "volume ls")
    volume="${STUB_INSTANCES}/$(asking_host)/volume"
    if [ -e "$volume" ]; then cat "$volume"; fi
    ;;
  "volume inspect") printf '%s\n' "${STUB_INSTANCES}/$(asking_host)/datadir" ;;
  *) exit 64 ;;
esac
