#!/usr/bin/env bash
printf '%s\n' "$*" >>"${STUB_LOG}"
printf '%s' "${NIX_CONFIG:-}" >"${STUB_SECRET}"
while [ "$1" != "--metadata-file" ]; do
	shift
done
printf '{"containerimage.digest": "sha256:probe"}' >"$2"
