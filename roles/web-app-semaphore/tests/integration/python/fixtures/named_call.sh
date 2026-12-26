#!/bin/sh
printf '%s %s %s\n' "$$" "${0##*/}" "$*"
exit 3
