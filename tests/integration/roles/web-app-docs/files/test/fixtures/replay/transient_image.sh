#!/usr/bin/env bash

case "$2" in
inspect) exit 1 ;;
rm) exit "${STUB_RM_RC:?}" ;;
esac
