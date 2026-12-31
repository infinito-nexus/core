#!/bin/sh
# Env: STARTED, GO
echo once >>"$STARTED"
read -r _ <"$GO"
exec /bin/cp "$@"
