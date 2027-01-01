#!/usr/bin/env bash
set -e
ulimit -l 64
if env | grep -q '^bootstrap.memory_lock=true$'; then
	echo "Unable to lock JVM Memory" >&2
fi
if ! env | grep -q '^node.store.allow_mmap=false$'; then
	echo "max virtual memory areas vm.max_map_count [65530] is too low" >&2
fi
test -f config/opensearch.yml
: >config/opensearch.keystore
: >data/node.lock
: >logs/gc.log
: >"$IMAGE/tmp/jna"
echo "OpenSearch serves"
