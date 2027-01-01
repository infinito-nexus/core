#!/bin/sh
case "$*" in
*--protocol=tcp*) grep -qx final "${STUB_DATADIR}/../server-up" ;;
*) test -e "${STUB_DATADIR}/../server-up" ;;
esac
