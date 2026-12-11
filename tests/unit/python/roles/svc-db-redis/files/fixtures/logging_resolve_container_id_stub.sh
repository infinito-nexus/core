#!/usr/bin/env bash
echo "$2" >> "${RESOLVE_LOG}"
printf 'cid-%s\n' "$2"
