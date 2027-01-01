#!/bin/sh
# Env: REAL_PYTHON
[ "$1 $2" = "-m pip" ] || exec "$REAL_PYTHON" "$@"
