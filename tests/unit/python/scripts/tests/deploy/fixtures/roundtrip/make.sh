#!/usr/bin/env bash
printf "%s\n" "$*" >>"${STUB_LOG}"
for arg in "$@"; do
	case "$arg" in app=*) echo "==> swarm drill complete: ${arg}" ;; esac
done
