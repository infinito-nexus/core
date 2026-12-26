#!/usr/bin/env bash
printf '%s\n' "$*" >> "${STUB_PHP_LOG}"
case "$*" in
  *"dbal:run-sql"*migration_versions*) touch "${STUB_MIGRATION_TABLE}" ;;
  *suitecrm:app:upgrade-finalize*)
    [[ -e "${STUB_MIGRATION_TABLE}" ]] || exit 8
    exit "${STUB_FINALIZE_RC}"
    ;;
  *"suitecrm:app:upgrade "*)
    compgen -G "tmp/package/upgrade/*.zip" > /dev/null || exit 9
    cp "${SUITECRM_SEED_DIR}/VERSION" VERSION
    rm -f public/installed.flag .tree-seeded
    exit "${STUB_UPGRADE_RC}"
    ;;
  *cache:warmup*) sleep "${STUB_WARMUP_SECONDS}"; exit "${STUB_WARMUP_RC}" ;;
esac
exit 0
