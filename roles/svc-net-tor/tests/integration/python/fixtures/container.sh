#!/usr/bin/env bash
# Param: $5 the command test.sh runs in the tor container; its node path is
#        rewritten to NODES_DIR and run on the host.
set -euo pipefail
in_container=/opt/chutney/net/nodes
exec sh -c "${5//"${in_container}"/"${NODES_DIR}"}"
