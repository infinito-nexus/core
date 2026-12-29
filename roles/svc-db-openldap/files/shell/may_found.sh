#!/usr/bin/env bash
# Param: ELECTOR_HOST_ID - host id of this instance, which holds no directory
# Param: ELECTOR_PEERS - host id of every instance, separated by commas
# Param: ELECTOR_PEER_TEMPLATE - address of an instance with {host} in place of its host id
# Param: LDAP_ROOT_DN - DN that reads the other instances
# Param: LDAP_SUFFIX - top entry of the directory
# Param: $1 - file with the password of LDAP_ROOT_DN
# Returns: 0 once a majority of the instances holds no directory, 1 as soon as one of them serves it
set -euo pipefail

IFS=',' read -r -a hosts <<<"${ELECTOR_PEERS:?}"
needed=$((${#hosts[@]} / 2))
no_such_object=32

while :; do
  empty=0
  for host in "${hosts[@]}"; do
    [ "${host}" != "${ELECTOR_HOST_ID:?}" ] || continue
    answer=0
    ldapsearch -x -o nettimeout=3 -H "ldap://${ELECTOR_PEER_TEMPLATE//\{host\}/${host}}" \
      -D "${LDAP_ROOT_DN:?}" -y "${1:?}" -s base -b "${LDAP_SUFFIX:?}" dn >/dev/null 2>&1 || answer=$?
    case "${answer}" in
    0) exit 1 ;;
    "${no_such_object}") empty=$((empty + 1)) ;;
    esac
  done
  [ "${empty}" -lt "${needed}" ] || exit 0
  echo "[openldap] HA: ${empty} of the ${needed} other instances a new directory needs say that they hold none" >&2
  sleep 2
done
