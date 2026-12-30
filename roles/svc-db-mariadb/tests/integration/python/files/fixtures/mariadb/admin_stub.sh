#!/bin/sh
case "$*" in
  *--protocol=tcp*) test -e "${STUB_DATADIR}/../answers" ;;
esac
