#!/bin/sh
echo "$CLOUDFLARE_API_TOKEN" >&2
exec "${0%/*}/tofu-real" "$@"
