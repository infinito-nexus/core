#!/bin/sh
# Env: EXPECTED_SERVER
[ "$4" = "$EXPECTED_SERVER" ] && [ -e "open-$5" ]
