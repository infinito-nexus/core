#!/bin/sh
# Param: UPGRADING  set while the image upgrades the data with a server that listens on its socket only
case "$*" in
*--protocol=tcp*) [ -z "${UPGRADING}" ] || exit 1 ;;
esac
[ "${MYSQL_PWD}" = "secret" ] || exit 1
echo information_schema
