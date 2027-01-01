#!/bin/sh
set -eu

APP_DIR="${SUITECRM_APP_DIR:?SUITECRM_APP_DIR must be baked into the image}"
WEB_USER="${SUITECRM_WEB_USER:?SUITECRM_WEB_USER must be baked into the image}"
WEB_GROUP="${SUITECRM_WEB_GROUP:?SUITECRM_WEB_GROUP must be baked into the image}"
INSTALL_FLAG="${APP_DIR}/public/installed.flag"
SEED_DIR="${SUITECRM_SEED_DIR:?SUITECRM_SEED_DIR must be baked into the image}"
APP_VERSION="${SUITECRM_APP_VERSION:?SUITECRM_APP_VERSION must be baked into the image}"
SIGNIN_LOG="${SUITECRM_IAM_SIGNIN_LOG:?SUITECRM_IAM_SIGNIN_LOG must name the class of the sign-in log}"
SIGNIN_LOG_IN_TREE="${APP_DIR}/extensions/Iam/backend/Security/SigninLog.php"
SEED_STAMP="${APP_DIR}/.tree-seeded"
EXTENSION_CONFIG_STAMP="${APP_DIR}/.extension-config.sha256"
TREE_VERSION_FILE="${APP_DIR}/VERSION"
UPGRADE_DIR="${APP_DIR}/tmp/package/upgrade"
UPGRADE_PACKAGE="SuiteCRM-${APP_VERSION}"

log() { printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "[suitecrm-entrypoint]" "$*" >&2; }

extension_config_hash() {
  find "${APP_DIR}/extensions" \( -path '*/config/*' -o -path '*/backend/*' \) -type f -print0 | sort -z | xargs -0 -r sha256sum | sha256sum | cut -d ' ' -f 1
}

version_lt() {
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n 1)" = "$1" ]
}

create_migration_table_with_three_byte_key() {
  php bin/console dbal:run-sql -n "CREATE TABLE IF NOT EXISTS migration_versions (version VARCHAR(1024) NOT NULL, executed_at DATETIME DEFAULT NULL, execution_time INT DEFAULT NULL, PRIMARY KEY (version)) DEFAULT CHARACTER SET utf8mb3 COLLATE utf8mb3_unicode_ci ENGINE = InnoDB"
}

upgrade_tree() {
  log "Upgrading the SuiteCRM tree from $1 to ${APP_VERSION}..."
  rm -rf "$UPGRADE_DIR"
  mkdir -p "$UPGRADE_DIR"
  (cd "$SEED_DIR" && zip -q -r -0 "${UPGRADE_DIR}/${UPGRADE_PACKAGE}.zip" .)
  php bin/console suitecrm:app:upgrade -n -t "$UPGRADE_PACKAGE"
  echo "installed" > "$INSTALL_FLAG"
  create_migration_table_with_three_byte_key
  php bin/console suitecrm:app:upgrade-finalize -n -t "$UPGRADE_PACKAGE" -m keep
  rm -rf "$UPGRADE_DIR"
  if [ "$(id -u)" -eq 0 ]; then
    find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name extensions -exec chown -R "$WEB_USER:$WEB_GROUP" {} +
  fi
  log "SuiteCRM tree upgraded to $(cat "$TREE_VERSION_FILE")."
}

if [ ! -d "$APP_DIR" ]; then
  log "ERROR: Application directory '$APP_DIR' does not exist."
  exit 1
fi

if [ -n "${SUITECRM_SAML_IDP_DESCRIPTOR_URL:-}" ]; then
  log "Fetching the IdP signing certificate from ${SUITECRM_SAML_IDP_DESCRIPTOR_URL}..."
  _descriptor=$(curl -fsS --connect-timeout 20 --max-time 25 --retry 20 --retry-all-errors --retry-delay 5 --proxy "${SUITECRM_OIDC_SOCKS_PROXY:-}" "$SUITECRM_SAML_IDP_DESCRIPTOR_URL")
  _tags=$(printf '%s' "$_descriptor" | tr '<' '\n')
  SAML_IDP_X509CERT=$(printf '%s' "$_tags" | awk -F'>' '/KeyDescriptor[^>]*use="signing"/ { s=1 } s && $1 ~ /X509Certificate$/ && $2 != "" { print $2; exit }')
  if [ -z "$SAML_IDP_X509CERT" ]; then
    SAML_IDP_X509CERT=$(printf '%s' "$_tags" | awk -F'>' '$1 ~ /X509Certificate$/ && $2 != "" { print $2; exit }')
  fi
  if [ -z "$SAML_IDP_X509CERT" ]; then
    log "ERROR: no X509Certificate in the IdP descriptor."
    exit 1
  fi
  export SAML_IDP_X509CERT
  log "IdP certificate loaded."
fi

TMPDIR="${APP_DIR}/tmp"
export TMPDIR
mkdir -p "$TMPDIR"
chown "$WEB_USER:$WEB_GROUP" "$TMPDIR"
chmod 775 "$TMPDIR"

BOOT_LOCK="${TMPDIR}/.suitecrm-boot.lock.d"
BOOT_LOCK_HEARTBEAT_SECONDS=10
BOOT_LOCK_STALE_SECONDS=120
BOOT_GUARD="${BOOT_LOCK}.takeover"
BOOT_DONE="${APP_DIR}/.boot-complete"

boot_settled() {
  [ -f "$BOOT_DONE" ] && [ -f "$INSTALL_FLAG" ] && [ ! -d "$UPGRADE_DIR" ] && [ "$(cat "$TREE_VERSION_FILE")" = "$APP_VERSION" ]
}

lock_is_stale() {
  [ "$1" -gt 0 ] && [ $(($(date +%s) - $1)) -ge "$BOOT_LOCK_STALE_SECONDS" ]
}

take_takeover_guard() {
  if mkdir "$BOOT_GUARD" 2>/dev/null; then
    return 0
  fi
  lock_is_stale "$(stat -c %Y "$BOOT_GUARD" 2>/dev/null || echo 0)" || return 1
  log "Stale takeover guard detected - removing it."
  rm -rf "$BOOT_GUARD"
  mkdir "$BOOT_GUARD" 2>/dev/null
}

_have_guard=0
release_takeover_guard() {
  if [ "$_have_guard" = "1" ]; then
    rmdir "$BOOT_GUARD"
    _have_guard=0
  fi
}

_heartbeat=""
_have_lock=0
release_boot_lock() {
  if [ "$_have_lock" = "1" ]; then
    _have_lock=0
    rmdir "$BOOT_LOCK" 2>/dev/null || true  # nocheck: shell-or-true -- a leader frozen past the stale window finds its lock taken over and gone
  fi
  kill "$_heartbeat" 2>/dev/null || true  # nocheck: shell-or-true -- an INT to the process group may have ended the heartbeat already
}

_waited=0
took_boot_lock() {
  if [ "$_waited" = "1" ] && boot_settled; then
    rmdir "$BOOT_LOCK"
  else
    _have_lock=1
  fi
}

_lock_tries=0
trap 'release_takeover_guard' EXIT
trap 'release_takeover_guard; exit 143' TERM INT
while :; do
  if mkdir "$BOOT_LOCK" 2>/dev/null; then
    took_boot_lock
    break
  fi
  _waited=1
  _lock_mtime=$(stat -c %Y "$BOOT_LOCK" 2>/dev/null || echo 0)
  if lock_is_stale "$_lock_mtime" && take_takeover_guard; then
    _have_guard=1
    if lock_is_stale "$(stat -c %Y "$BOOT_LOCK" 2>/dev/null || echo 0)"; then
      log "Stale boot lock detected - taking over the boot."
      rm -rf "$BOOT_LOCK"
      if mkdir "$BOOT_LOCK" 2>/dev/null; then
        release_takeover_guard
        took_boot_lock
        break
      fi
    fi
    release_takeover_guard
  fi
  _lock_tries=$((_lock_tries + 1))
  if [ "$_lock_tries" -ge 420 ]; then
    log "ERROR: timed out waiting for the boot lock or install flag."
    exit 1
  fi
  sleep 5
done

if [ "$_have_lock" = "1" ]; then
  trap 'release_boot_lock' EXIT
  trap 'release_boot_lock; exit 143' TERM INT
  (
    set +e
    while sleep "$BOOT_LOCK_HEARTBEAT_SECONDS"; do
      touch -c "$BOOT_LOCK"
    done
  ) </dev/null >/dev/null 2>&1 &
  _heartbeat=$!

  CACHE_REFRESH=0
  if [ ! -f "$BOOT_DONE" ]; then
    CACHE_REFRESH=1
    log "No completed boot recorded - the prod cache will be refreshed."
  fi
  rm -f "$BOOT_DONE"

  install -D -m 0444 "$SIGNIN_LOG" "${SIGNIN_LOG_IN_TREE}.new"
  mv -f "${SIGNIN_LOG_IN_TREE}.new" "$SIGNIN_LOG_IN_TREE"

  if [ -d "$UPGRADE_DIR" ] || [ -f "$INSTALL_FLAG" ]; then
    _tree_version=$(cat "$TREE_VERSION_FILE")
    if version_lt "$APP_VERSION" "$_tree_version"; then
      log "ERROR: volume tree is ${_tree_version}, newer than the image's ${APP_VERSION}; SuiteCRM cannot downgrade, pin ${_tree_version} or later."
      exit 1
    fi
    if [ -d "$UPGRADE_DIR" ] || [ "$_tree_version" != "$APP_VERSION" ]; then
      upgrade_tree "$_tree_version"
      CACHE_REFRESH=1
    fi
  elif [ ! -f "$SEED_STAMP" ]; then
    log "Seeding SuiteCRM tree from ${SEED_DIR} into ${APP_DIR}..."
    if [ "$(id -u)" -eq 0 ]; then
      cp -a "${SEED_DIR}/." "${APP_DIR}/"
    else
      cp -Rf "${SEED_DIR}/." "${APP_DIR}/"
    fi
    log "Seed complete."
  fi
  cat "$TREE_VERSION_FILE" > "$SEED_STAMP"
  chown "$WEB_USER:$WEB_GROUP" "$SEED_STAMP"

  if [ ! -f "$INSTALL_FLAG" ]; then
    CACHE_REFRESH=1
    log "SuiteCRM 8 is not installed - performing automated installation..."

    php bin/console suitecrm:app:install \
        -u "$SUITECRM_ADMIN_USERNAME" \
        -p "$SUITECRM_ADMIN_PASSWORD" \
        -U "$SUITECRM_DB_USER" \
        -P "$SUITECRM_DB_PASSWORD" \
        -H "$SUITECRM_DB_HOST" \
        -Z "$SUITECRM_DB_PORT" \
        -N "$SUITECRM_DB_NAME" \
        -S "$SUITECRM_URL" \
        -d "no"

    echo "installed" > "$INSTALL_FLAG"
    chown "$WEB_USER:$WEB_GROUP" "$INSTALL_FLAG"

    log "SuiteCRM installation completed successfully."
  else
    log "SuiteCRM already installed - skipping installer."
  fi

  _extension_config_hash=$(extension_config_hash)
  _cached_extension_config_hash=""
  if [ -f "$EXTENSION_CONFIG_STAMP" ]; then
    _cached_extension_config_hash=$(cat "$EXTENSION_CONFIG_STAMP")
  fi
  if [ -d "${APP_DIR}/cache/prod" ] && [ "$_extension_config_hash" != "$_cached_extension_config_hash" ]; then
    CACHE_REFRESH=1
    log "Extension config or backend code differs from the one the prod cache was built from - refreshing it."
  fi

  _cache_ok=1
  if [ "$CACHE_REFRESH" = "1" ] || [ ! -d "${APP_DIR}/cache/prod" ]; then
    log "Clearing Symfony cache..."
    php bin/console cache:clear --no-warmup || _cache_ok=0
    php bin/console cache:warmup || _cache_ok=0
  else
    log "Existing prod cache - skipping cache:clear/warmup."
  fi

  if [ "$CACHE_REFRESH" = "1" ]; then
    chown -R "$WEB_USER:$WEB_GROUP" "${APP_DIR}/public/legacy"
  fi

  chown -R "$WEB_USER:$WEB_GROUP" "${APP_DIR}/cache" "${APP_DIR}/public/legacy/cache" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

  chown -R "$WEB_USER:$WEB_GROUP" "${APP_DIR}/logs"

  if [ "$_cache_ok" = "1" ]; then
    printf '%s\n' "$_extension_config_hash" > "$EXTENSION_CONFIG_STAMP"
    printf '%s\n' "$APP_VERSION" > "$BOOT_DONE"
  else
    log "WARNING: the Symfony cache pass failed - serving without the boot marker so the next leader refreshes the cache."
  fi
  release_boot_lock
  trap - EXIT TERM INT
else
  log "SuiteCRM booted by another replica - skipping installer and cache pass."
fi

log "Starting $*..."
exec "$@"
