#!/bin/sh
# Env: EXPECTED_NAME EXPECTED_RESOLVER
echo "$*" >>asked
[ "$3" = "$EXPECTED_NAME" ] && [ "$4" = "$EXPECTED_RESOLVER" ] && [ -e finds ]
