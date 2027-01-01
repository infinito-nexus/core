#!/bin/sh
# Env: POD_USER KUBECTL_ANSWERS
[ -n "$2" ] || {
  echo "$POD_USER"
  exit 0
}
case "$1 $2" in
"-u root") echo 0 ;;
"-u "*) cat "$KUBECTL_ANSWERS/$2.account" ;;
*) exit 1 ;;
esac
