#!/usr/bin/env bash
if [ "$1" = "-c" ]; then
	exec "$STUB_PYTHON" "$@"
fi
if [ "$1 $2 $3" = "-m passledger select" ]; then
	printf 'tests/unit/test_picked.py\n'
	exit 0
fi
if [ "$1" = "-m" ]; then
	printf 'PYTHONPYCACHEPREFIX=%s\n' "${PYTHONPYCACHEPREFIX-<unset>}"
	printf 'PYTHONDONTWRITEBYTECODE=%s\n' "${PYTHONDONTWRITEBYTECODE-<unset>}"
	printf 'ARGV=%s\n' "$*"
fi
exit 0
