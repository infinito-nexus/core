#!/usr/bin/env bash
script="$1"
shift
# shellcheck source=/dev/null
source "$script"
_cache_retry_nexus() {
	echo "nexus $*"
	return 1
}
_cache_retry_invalidate_nexus
