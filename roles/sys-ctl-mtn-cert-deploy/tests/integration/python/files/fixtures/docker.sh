#!/usr/bin/env bash
# Param: STUB_STACK  directory with `mounts/<container id>`, one mount source per line
set -euo pipefail

[ "$1" = "inspect" ]
shift
while [ "$#" -gt 0 ]; do
	case "$1" in
	--type | --format) shift ;;
	*) cat "${STUB_STACK:?}/mounts/$1" ;;
	esac
	shift
done
