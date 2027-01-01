#!/bin/sh
folder="$(dirname "$0")"
if rm "${folder}/silent" 2>/dev/null; then
	echo "etcdserver: leader changed" >&2
	exit 1
fi
exec cat "${folder}/servers.json"
