#!/usr/bin/env bash
echo "$1 $2" >> "${PROBE_LOG}"
[ "$2" = "${PRIMARY_KEY}" ]
