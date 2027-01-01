#!/bin/bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/svc-db-openldap/tests/integration/python/files/kubernetes/test_real_servers.py
# Arguments:
#   $1  the name of the new directory
#   $2  the checksum of its entries
# Input: the entries as LDIF
# Output: how many entries it holds
set -euo pipefail

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

name="$1" checksum="$2"
if ! is_generation "${name}" || [[ -e "${DATA_FOLDER}/${name}" ]]; then
  say "no name of a new directory: ${name}"
  exit 1
fi
fresh="${DATA_FOLDER}/${name}" settings="${RUN_FOLDER:?}/load-${name}"

clean_up() {
  rm -rf "${fresh}" "${settings}" "${settings}.ldif"
}

forget_others
trap clean_up EXIT
mkdir "${fresh}"
write_settings "${name}" "${settings}"
sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | slapadd -q -w -n 1 -F "${settings}" >&2; } 4>&1)"
if [[ "${sum%% *}" != "${checksum}" ]]; then
  say "the entries did not arrive complete"
  exit 1
fi
count="$(slapcat -n 1 -F "${settings}" | grep -c '^dn:')"
touch "${fresh}/complete"
sync -f "${fresh}/complete"
trap - EXIT
rm -rf "${settings}"
echo "${count}"
