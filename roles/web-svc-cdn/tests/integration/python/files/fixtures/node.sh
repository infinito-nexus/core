#!/usr/bin/env bash
# Param: $2  require('<package.json>').<key> || ''
set -eu
file="${2#*\'}"
key="${2##*).}"
exec jq -r --arg key "${key%% *}" '.[$key] // ""' "${file%%\'*}"
