#!/usr/bin/env bash
if [ "$1 $2 $3" = "-m cli.administration.infra attach" ]; then
	printf 'python %s\n' "$*" >>"${STUB_LOG}"
	[ -z "${STUB_INFRA_NETWORK:-}" ] || printf '%s\n' "${STUB_INFRA_NETWORK}"
	exit 0
fi
if [ "$1 $2" = "-m $STUB_STACK_FLAGS_MODULE" ]; then
	printf -- '-p\n%s\n-f\ncompose.yml\n' "${INFINITO_STACK_NAME}"
	exit 0
fi
exec "$STUB_PYTHON" "$@"
