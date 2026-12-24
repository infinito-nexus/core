#!/usr/bin/env bash
#
# Usage:
#   composer_install_extension.sh MW_USER HTML_DIR EXT_NAME EXT_BRANCH
#
# Required env, supplied by the calling Ansible task:
#   MW_CID                     resolved container id (resolve_host_cid), local to this node
set -euo pipefail

MW_USER="$1"
HTML_DIR="$2"
EXT_NAME="$3"
EXT_BRANCH="$4"

CONTAINER="${MW_CID:?MW_CID env var (resolved container id) required}"

container exec -u "$MW_USER" "$CONTAINER" \
	bash /tmp/composer_install.sh "${HTML_DIR}/extensions/${EXT_NAME}" "$EXT_BRANCH" "$EXT_NAME"
