#!/usr/bin/env bash
printf '%s\n' "$*" >> "${STUB_PHP_LOG}"
case "$*" in
  *suitecrm:app:upgrade-finalize*) exit "${STUB_FINALIZE_RC}" ;;
  *"suitecrm:app:upgrade "*)
    compgen -G "tmp/package/upgrade/*.zip" > /dev/null || exit 9
    cp "${SUITECRM_SEED_DIR}/VERSION" VERSION
    rm -f public/installed.flag .tree-seeded
    exit "${STUB_UPGRADE_RC}"
    ;;
  *suitecrm:app:install*) exit "${STUB_INSTALL_RC}" ;;
  *cache:warmup*) sleep "${STUB_WARMUP_SECONDS}"; exit "${STUB_WARMUP_RC}" ;;
esac
exit 0
