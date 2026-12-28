#!/bin/sh
# Env: FAKE_CALLS - the file that gets one line per call
printf '%s %s\n' "${0##*/}" "$*" >>"$FAKE_CALLS"
