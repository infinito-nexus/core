#!/usr/bin/env bash
# Param: <instance>/temporary-server - a creation starts a temporary server first, which stops soon after the deploy asked it
# Param: <instance>/recovering - exists while the server recovers from a crash and does not answer
instance="$(dirname "${STUB_DATADIR}")"
printf '{"read_only": 1, "master": ""}' > "${instance}/server.json"
if [ ! -d "${STUB_DATADIR}/mysql" ]; then
  mkdir "${STUB_DATADIR}/mysql"
  touch "${STUB_DATADIR}/mysql/rows"
  echo "created a new database" >> "${STUB_LOG}"
  if [ -e "${instance}/temporary-server" ]; then
    echo temporary > "${instance}/server-up"
    until [ -e "${instance}/asked" ]; do "${REAL_SLEEP}" 0.2; done
    "${REAL_SLEEP}" 2
    rm "${instance}/server-up"
    "${REAL_SLEEP}" 1
  fi
fi
while [ -e "${instance}/recovering" ]; do "${REAL_SLEEP}" 0.2; done
echo final > "${instance}/server-up"
exec "${REAL_SLEEP}" 300
