#!/usr/bin/env bash
# Param STUB_TRUSTSTORE: the truststore the indexer starts with
set -eu
printf 'argument %s\n' "$@"
cat "${STUB_TRUSTSTORE:?}"
