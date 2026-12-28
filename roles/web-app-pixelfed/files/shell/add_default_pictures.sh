#!/usr/bin/env bash
# Args: <stage_dir> <container_id> <user> <public_storage_dir> <picture>...
set -euo pipefail

stage="$1"
cid="$2"
user="$3"
public="$4"
shift 4

tar -C "$stage" -cf - "$@" |
	container exec -i -u "$user" "$cid" tar -C "$public" --skip-old-files -xf -
