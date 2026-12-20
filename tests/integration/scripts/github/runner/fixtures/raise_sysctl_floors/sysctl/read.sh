#!/usr/bin/env bash
if [ "$1" != -n ]; then echo "sysctl $1 ran without sudo" >&2; exit 98; fi
grep -m1 "^$2 " "${STUB_STATE}" | cut -d" " -f2-
