#!/usr/bin/env bash
# Param $1: owner and group, numbers the host of the test need not know
# Param $2: file that gets them
# Param FAKE_BREAKS_AT: ending of the file whose turn breaks the run off, empty for none
[[ "$1" =~ ^0:[0-9]+$ && -e "$2" ]] || exit 1
[[ -z "${FAKE_BREAKS_AT:-}" || "$2" != *"${FAKE_BREAKS_AT}" ]]
