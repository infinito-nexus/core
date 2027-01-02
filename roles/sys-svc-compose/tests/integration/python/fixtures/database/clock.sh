#!/bin/sh
# Param: $0  the command it stands in for: date tells the clock, sleep moves it on
# Param: STUB_ROOT  the directory of the run, which holds the file clock with its seconds
now="$(cat "${STUB_ROOT}/clock")"
case "${0##*/}" in
date) echo "${now}" ;;
sleep) echo "$((now + $1))" >"${STUB_ROOT}/clock" ;;
esac
