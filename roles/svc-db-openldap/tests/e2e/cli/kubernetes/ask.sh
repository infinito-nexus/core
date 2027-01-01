#!/bin/bash
# Output: how far this instance and each other one have copied, whether it takes
#         writes, and the connections of its server
set -u

# shellcheck source=roles/svc-db-openldap/files/shell/kubernetes/common.sh
. "${SCRIPTS:?}/common.sh"

echo "own $(own_progress | tr '\n' ' ')"
printf '%s\n' "${HOSTS[@]}"
timeout "${ANSWER_SECONDS:?}" ldapsearch -Q -LLL -Y EXTERNAL -H ldapi:/// -b cn=config "(olcSuffix=${SUFFIX:?})" olcReadOnly
cat /proc/net/tcp /proc/net/tcp6
