#!/usr/bin/env bash
# Runs in the container of the Wazuh indexer, as its own user: starts it and its
# Engine for a test job, without certificates and accounts.
# Param: $1  the configuration of the indexer
set -euo pipefail

home=/usr/share/wazuh-indexer
export OPENSEARCH_PATH_CONF=/tmp/config

cp -r "${home}/config" "${OPENSEARCH_PATH_CONF}"
cp "${1:?Usage: start.sh <configuration>}" "${OPENSEARCH_PATH_CONF}/opensearch.yml"
"${home}/engine/run_engine.sh" &
exec "${home}/bin/opensearch"
