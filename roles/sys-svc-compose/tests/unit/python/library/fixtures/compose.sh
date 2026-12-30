#!/bin/sh
pwd -P > "${FAKE_COMPOSE_RECORD}"
printf '%s\n' "$@" >> "${FAKE_COMPOSE_RECORD}"
printf '%s' "${FAKE_COMPOSE_STDOUT}"
printf '%s' "${FAKE_COMPOSE_STDERR}" >&2
exit "${FAKE_COMPOSE_RC}"
