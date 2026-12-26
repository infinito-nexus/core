#!/usr/bin/env bash
# Param: every argument is a test file that has to run as root and may not be skipped.
set -euo pipefail

# shellcheck source=scripts/meta/env/load.sh
source "$(dirname "${BASH_SOURCE[0]}")/../../meta/env/load.sh"

if ! command -v nft >/dev/null; then
	sudo apt-get update --quiet
	sudo apt-get install --yes --quiet nftables
fi
report="$(mktemp)"
trap 'rm -f "${report}"' EXIT
sudo env "PATH=${PATH}" "PYTHONPATH=${PYTHONPATH}" PYTHONDONTWRITEBYTECODE=1 \
	"${PYTHON}" -m pytest "$@" -rs -p no:cacheprovider \
	--import-mode=importlib \
	-o consider_namespace_packages=true \
	-o python_functions= | tee "${report}"
if grep -qE '[0-9]+ skipped' "${report}"; then
	echo "a test that has to run as root was skipped" >&2
	exit 1
fi
