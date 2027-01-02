#!/usr/bin/env bash
#   STUB_LOG            file that receives one line per call
#   STUB_REFUSED        a call that contains this text fails; empty refuses none
#   STUB_ARCHITECTURES  space-separated architectures every image serves
set -euo pipefail

printf '%s\n' "$*" >>"${STUB_LOG:?}"
if [[ -n "${STUB_REFUSED}" && "$*" == *"${STUB_REFUSED}"* ]]; then
	exit 1
fi
read -r -a architectures <<<"${STUB_ARCHITECTURES}"
case "$1 $2 ${3:-}" in
"buildx imagetools inspect")
	sum="$(printf '%s' "$4" | sha256sum)"
	jq -cn --arg sum "${sum%% *}" '{mediaType: "index", digest: "sha256:\($sum)"}'
	;;
"manifest inspect "*)
	jq -cn '{manifests: [$ARGS.positional[] | {platform: {architecture: .}}]}' --args "${architectures[@]}"
	;;
esac
