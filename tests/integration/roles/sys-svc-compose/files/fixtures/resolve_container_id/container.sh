#!/bin/sh
case "$1 $2" in
"ps --filter") printf '%s\n' "${FAKE_LOCAL_ID}" | grep . ;;
"node ls") [ -n "${FAKE_MANAGER}" ] ;;
"service ls") [ -z "${FAKE_LIST_FAILS}" ] && printf '%s\n' "${FAKE_SERVICES}" ;;
"service ps") printf '%s\n' "${FAKE_TASK_ID}" | grep . ;;
"inspect --type=task") printf '%s\n' "${FAKE_TASK_CONTAINER_ID}" | grep . ;;
"inspect --type=container") [ -n "${FAKE_CONTAINER_LOCAL}" ] ;;
*) exit 2 ;;
esac
