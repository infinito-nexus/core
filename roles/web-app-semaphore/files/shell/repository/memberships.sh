#!/usr/bin/env bash
# Env of the survey:
#   WORKSPACES  the workspace ids, lowercase UUIDs separated by commas
#
# Env of the Workspaces project:
#   KC_URL, KC_REALM, KC_CLIENT_ID  the Keycloak side
#   KC_CLIENT_SECRET  the secret of the client workspace-members, a Semaphore secret
#   BAO_CACERT        under self_signed, the deployment CA an https KC_URL is verified with
#   INFINITO_SRC_DIR  the core tree of the runner image
set -euo pipefail

SCRIPT="memberships.sh"
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

one="${WORKSPACE_PATTERN#^}"
one="${one%$}"
refuse_arguments 0 "$@"
require WORKSPACES "^${one}(,${one})*$"

open_workdir
use_keycloak "${TASK_WORKDIR}"
python3 "${KEYCLOAK_HELPERS}/workspace/memberships.py"
