#!/usr/bin/env bash
# Param:
#   $1  checkout of the i8-role-<name> repository
#   $2  role the repository holds under roles/<role>
set -euo pipefail

repository="$1"
role="$2"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../../.." && pwd)"

if [[ ! "${role}" =~ ^[a-z0-9-]+(_[a-z0-9-]+)?$ ]]; then
	echo "::error title=role name::'${role}' is no role name" >&2
	exit 1
fi
if [[ ! -d "${repository}/roles/${role}" ]]; then
	echo "::error title=role missing::${repository}/roles/${role} does not exist" >&2
	exit 1
fi
if [[ -e "${REPO_ROOT}/roles/${role}" ]]; then
	echo "::error title=role name taken::roles/${role} exists at the pinned core commit; rename the role" >&2
	exit 1
fi
cp -a "${repository}/roles/${role}" "${REPO_ROOT}/roles/${role}"
