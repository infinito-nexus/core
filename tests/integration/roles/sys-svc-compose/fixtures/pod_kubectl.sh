#!/bin/sh
# Env: KUBECTL_ANSWERS
if [ "$1" = get ]; then
	cat "$KUBECTL_ANSWERS/$4.json"
	exit
fi
while [ "$1" != "--" ]; do shift; done
shift
exec env -i "PATH=$PATH" "$@"
