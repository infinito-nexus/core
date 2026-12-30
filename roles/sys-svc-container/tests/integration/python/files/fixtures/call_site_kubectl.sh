#!/bin/sh
# Env: KUBECTL_LOG KUBECTL_ANSWERS
{
	printf '%s ' "$@" | tr '\n' ' '
	echo
} >>"$KUBECTL_LOG"
[ "$1" != get ] || cat "$KUBECTL_ANSWERS/$4.json"
