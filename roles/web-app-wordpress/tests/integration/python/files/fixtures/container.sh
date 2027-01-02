#!/bin/sh
# Environment: STUB_ROOT is the directory that holds wp, STUB_ADDRESSES the addresses of every site the container knows.
while [ "$1" != wordpress ]; do shift; done
shift
export INFINITO_NETWORK_BASE_URLS="${STUB_ADDRESSES}"
PATH="${STUB_ROOT}:${PATH}" exec "$@"
