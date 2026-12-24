#!/usr/bin/env bash
# Param: STUB_STARTED  file that receives the cache bounds, the registries and then one argument per line
printf '%s\n' "max_size=$CACHE_MAX_SIZE inactive=$CACHE_INACTIVE " "${REGISTRIES}" "$@" >"${STUB_STARTED:?}"
