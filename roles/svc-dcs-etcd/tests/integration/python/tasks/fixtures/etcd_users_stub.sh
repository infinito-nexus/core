#!/bin/sh
# Param: STUB_ROOT    - holds users/<name> with the password of each user, and auth-on while logins are required
# Param: ETCDCTL_USER - name:password of the login, as etcdctl takes it
set -eu
users="${STUB_ROOT}/users"

while [ "$1" != etcdctl ]; do
  shift
done
shift

if [ -e "${STUB_ROOT}/auth-on" ]; then
  login="${ETCDCTL_USER:-}"
  if [ -z "${login}" ]; then
    echo "user name is empty" >&2
    exit 1
  fi
  if [ "$(cat "${users}/${login%%:*}")" != "${login#*:}" ]; then
    echo "authentication failed, invalid user ID or password" >&2
    exit 1
  fi
fi

case "$1 $2" in
  "auth status") echo "Authentication Status: false" ;;
  "auth enable") : > "${STUB_ROOT}/auth-on" ;;
  "user list" | "role list") ls "${users}" ;;
  "user add" | "user passwd")
    IFS= read -r password
    printf '%s' "${password}" > "${users}/$3"
    ;;
esac
