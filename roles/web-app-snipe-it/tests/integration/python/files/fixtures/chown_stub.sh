#!/usr/bin/env bash
echo "$*" >>"${CHOWN_CALLS}"
exit "${CHOWN_RC}"
