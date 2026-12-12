#!/usr/bin/env bash
if [ "$1" = "-c" ]; then
	exec "$STUB_PYTHON" "$@"
fi
if [ "$1" = "-m" ]; then
	printf 'PYTHONPYCACHEPREFIX=%s\n' "${PYTHONPYCACHEPREFIX-<unset>}"
	printf 'PYTHONDONTWRITEBYTECODE=%s\n' "${PYTHONDONTWRITEBYTECODE-<unset>}"
fi
exit 0
