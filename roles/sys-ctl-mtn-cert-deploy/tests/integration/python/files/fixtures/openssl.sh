#!/usr/bin/env bash
# Param: STUB_OPENSSL  the real openssl, which answers everything but s_client
# Param: STUB_LOG      file that receives the shell-quoted arguments of each s_client call
# Param: STUB_PROBES   directory with `<host>:<port>`, what s_client prints; no file is a failed handshake
set -euo pipefail

if [ "$1" != "s_client" ]; then
	exec "${STUB_OPENSSL:?}" "$@"
fi

{
	printf '%q ' "$@"
	printf '\n'
} >>"${STUB_LOG:?}"

while [ "$1" != "-connect" ]; do
	shift
done
cat "${STUB_PROBES:?}/$2"
