#!/usr/bin/env bash
printf 'docker %s\n' "$*" >>"$STUB_LOG"
case "$1" in
ps)
	if [[ -n "$STUB_DOCKER_FAILS" ]]; then
		echo "Cannot connect to the Docker daemon" >&2
		exit 1
	fi
	[[ -n "$STUB_MOUNTED" ]] && echo infinito-package-cache-frontend
	;;
inspect)
	if [[ -n "$STUB_INSPECT_FAILS" ]]; then
		echo "Error: No such object" >&2
		exit 1
	fi
	[[ -n "$STUB_NO_MAP" ]] || echo "$STUB_MOUNTED"
	;;
esac
exit 0
