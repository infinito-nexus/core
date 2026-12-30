#!/usr/bin/env bash
instance="$(dirname "${STUB_DATADIR}")"
rm -f "${instance}/answers"
if [ ! -d "${STUB_DATADIR}/mysql" ]; then
  mkdir "${STUB_DATADIR}/mysql"
  echo "created a new database" >> "${STUB_LOG}"
  if [ -e "${instance}/creation-hangs" ]; then
    touch "${STUB_DATADIR}/mysql/half"
    exec "${REAL_SLEEP}" 60
  fi
fi
touch "${instance}/answers"
exec "${REAL_SLEEP}" 60
