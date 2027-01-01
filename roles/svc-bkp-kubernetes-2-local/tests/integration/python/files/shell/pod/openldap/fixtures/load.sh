#!/bin/bash
printf 'load %s %s\n' "$1" "$2"
cat
exit "${ENDS:?}"
