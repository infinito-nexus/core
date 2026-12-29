#!/bin/sh
# Param: STUB_DATA_ROOT directory Docker names as its data root.
# Param: STUB_DRIVER_STATUS what Docker answers about its storage driver.
# Param: STUB_CALLS file that gets one line per call that asks nothing.
set -eu

case "$*" in
"info --format {{.DockerRootDir}}") echo "${STUB_DATA_ROOT}" ;;
"info --format {{.DriverStatus}}") echo "${STUB_DRIVER_STATUS}" ;;
*) echo "$*" >>"${STUB_CALLS}" ;;
esac
