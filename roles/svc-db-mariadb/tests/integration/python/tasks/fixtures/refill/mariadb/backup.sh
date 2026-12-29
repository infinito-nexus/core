#!/usr/bin/env bash
# Param: <instance>/backup-hangs - exists while a backup sends nothing
case "$1" in
  --backup)
    if [ -e "${STUB_DATADIR}/../backup-hangs" ]; then exec "${REAL_SLEEP}" 300; fi
    tar -C "${STUB_DATADIR}" -c mysql
    ;;
  --prepare) printf 'mariadb-bin.000001\t4\t0-1-1\n' > "${STUB_DATADIR}/mariadb_backup_binlog_info" ;;
esac
