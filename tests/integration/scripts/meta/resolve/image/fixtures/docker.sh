#!/usr/bin/env bash
printf '%s\n' "$*" >>"${FAKE_DOCKER_CALLS}"
exit 1
