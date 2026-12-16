#!/bin/sh
# Serialize the image entrypoint's install/upgrade per image version across N swarm
# replicas that share the /var/www/html NFS volume, then start the server
# ourselves on every replica. With --wait-ready <cmd...> instead: block until
# the ready marker names this image version, then exec cmd. Swarm ignores depends_on, and any
# EspoCRM PHP run mid-install (daemon/websocket app-check) leaves NFS
# silly-rename files in data/cache that make the installer's rm/rebuild fail.
set -eu

log() { printf '%s %s\n' "[entrypoint]" "$*" >&2; }

bool_norm () {
  v="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]' 2>/dev/null || true)"
  case "$v" in
    1|true|yes|on)  echo "true" ;;
    0|false|no|off|"") echo "false" ;;
    *) echo "false" ;;
  esac
}

APP_DIR="/var/www/html"
SESSION_DIR="${APP_DIR}/data/.sessions"
BOOT_LOCK="${APP_DIR}/data/.infinito-espocrm-boot.lock.d"
READY_MARKER="${APP_DIR}/data/.infinito-espocrm-boot.ready"
: "${ESPOCRM_ENTRYPOINT_SCRIPT_ORIGINAL:?ESPOCRM_ENTRYPOINT_SCRIPT_ORIGINAL is required}"
ORIG_ENTRYPOINT="$ESPOCRM_ENTRYPOINT_SCRIPT_ORIGINAL"
: "${ESPOCRM_WEB_UID:?ESPOCRM_WEB_UID is required}"
: "${ESPOCRM_WEB_GID:?ESPOCRM_WEB_GID is required}"
WEB_OWNER="${ESPOCRM_WEB_UID}:${ESPOCRM_WEB_GID}"
: "${ESPOCRM_VERSION:?ESPOCRM_VERSION is required (set by the espocrm/espocrm image)}"
: "${ESPOCRM_CONFIG_LOGGER__PATH:?ESPOCRM_CONFIG_LOGGER__PATH is required}"
LOG_DIR="${APP_DIR}/$(dirname "$ESPOCRM_CONFIG_LOGGER__PATH")"
LOG_STEM="$(basename "$ESPOCRM_CONFIG_LOGGER__PATH" .log)"

marker_current() {
  [ -f "$READY_MARKER" ] && [ "$(cat "$READY_MARKER")" = "$ESPOCRM_VERSION" ]
}

ensure_currency_list() {
  _currencies="$("${APP_DIR}/bin/command" config:get currencyList --json)"
  _default_currency="$("${APP_DIR}/bin/command" config:get defaultCurrency)"
  _base_currency="$("${APP_DIR}/bin/command" config:get baseCurrency)"
  # shellcheck disable=SC2016
  _merged="$(php -r '$list = json_decode($argv[1], true); $merged = array_values(array_unique(array_merge($list, [$argv[2], $argv[3]]))); if ($merged !== $list) { echo json_encode($merged); }' "$_currencies" "$_default_currency" "$_base_currency")"
  if [ -n "$_merged" ]; then
    "${APP_DIR}/bin/command" config:set currencyList "$_merged" --type=json
    log "Added the default currency ${_default_currency} and base currency ${_base_currency} to currencyList: ${_merged}"
  fi
}

if [ "${1:-}" = "--wait-ready" ]; then
  shift
  if [ "$#" -eq 0 ]; then
    log "ERROR: --wait-ready requires a command to exec."
    exit 1
  fi
  if ! marker_current; then
    log "Waiting for the boot ready marker of ${ESPOCRM_VERSION} before starting: $*"
  fi
  waited=0
  until marker_current; do
    if [ "$waited" -ge "${ESPOCRM_WAIT_READY_TIMEOUT_S:-1800}" ]; then
      log "ERROR: ready marker of ${ESPOCRM_VERSION} did not appear within ${ESPOCRM_WAIT_READY_TIMEOUT_S:-1800}s; giving up."
      exit 1
    fi
    sleep 5
    waited=$((waited + 5))
  done
  log "Exec: $*"
  exec "$@"
fi

MAINTENANCE="$(bool_norm "${ESPOCRM_SEED_MAINTENANCE_MODE:-}")"
CRON_DISABLED="$(bool_norm "${ESPOCRM_SEED_CRON_DISABLED:-}")"
USE_CACHE="$(bool_norm "${ESPOCRM_SEED_USE_CACHE:-}")"
log "Flags: maintenance=${MAINTENANCE} cron_disabled=${CRON_DISABLED} use_cache=${USE_CACHE}"

: "${ESPOCRM_SCRIPT_SEED:?missing ESPOCRM_SCRIPT_SEED}"
SEED_CONFIG_SCRIPT="${ESPOCRM_SCRIPT_SEED}"

_have_lock=0
_lock_tries=0
while :; do
  if marker_current; then
    break
  fi
  if mkdir "$BOOT_LOCK" 2>/dev/null; then
    _have_lock=1
    break
  fi
  _lock_mtime=$(stat -c %Y "$BOOT_LOCK" 2>/dev/null || echo 0)
  if [ "$_lock_mtime" -gt 0 ] && [ $(($(date +%s) - _lock_mtime)) -ge 1800 ]; then
    log "Stale boot lock detected - removing it and retrying."
    rmdir "$BOOT_LOCK" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
    continue
  fi
  _lock_tries=$((_lock_tries + 1))
  if [ "$_lock_tries" -ge 180 ]; then
    log "ERROR: timed out waiting for the boot lock or ready marker."
    exit 1
  fi
  sleep 5
done

if [ "$_have_lock" = "1" ]; then
  trap 'rmdir "$BOOT_LOCK" 2>/dev/null || true' EXIT
  trap 'rmdir "$BOOT_LOCK" 2>/dev/null || true; exit 143' TERM INT  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

  mkdir -p "$SESSION_DIR"
  chown "$WEB_OWNER" "$SESSION_DIR" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

  if [ -f "${APP_DIR}/data/config.php" ]; then
    rm -rf "${APP_DIR}/data/cache"
    _data_version="$("${APP_DIR}/bin/command" config:get version)"
    log "Data version ${_data_version}, image version ${ESPOCRM_VERSION}"
    # shellcheck disable=SC2016
    if php -r 'exit(version_compare($argv[1], $argv[2], ">") ? 0 : 1);' "$_data_version" "$ESPOCRM_VERSION"; then
      log "ERROR: the data was written by EspoCRM ${_data_version}, newer than this image (${ESPOCRM_VERSION}); refusing the downgrade. Pin ${_data_version} or newer."
      exit 1
    fi
    ensure_currency_list
  fi

  if [ -x "$ORIG_ENTRYPOINT" ]; then
    log "Running image entrypoint init via $ORIG_ENTRYPOINT"
    _init_rc=0
    _init_trace="/tmp/espocrm-init-trace.log"
    bash -x "$ORIG_ENTRYPOINT" apache2 -v 2>"$_init_trace" || _init_rc=$?
    grep -E '^(info|warning|error):' "$_init_trace" >&2 || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
    if [ "$_init_rc" -ne 0 ]; then
      log "ERROR: image entrypoint init failed (rc=$_init_rc); last trace lines:"
      tail -n 40 "$_init_trace" >&2 || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
      log "----- ${LOG_DIR} (newest) -----"
      _newest_log=$(find "${LOG_DIR}/" -maxdepth 1 -name '*.log' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -n 1 | cut -d' ' -f2-)
      if [ -n "$_newest_log" ]; then
        tail -n 60 "$_newest_log" >&2 || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
      else
        log "(no app log found)"
      fi
      exit "$_init_rc"
    fi
  else
    log "ERROR: image entrypoint not found at $ORIG_ENTRYPOINT; an image bump moved it and upgrades/config seeding would silently stop."
    exit 1
  fi

  if [ ! -f "${APP_DIR}/bootstrap.php" ]; then
    log "ERROR: ${APP_DIR}/bootstrap.php is missing after the image entrypoint ran."
    exit 1
  fi

  if [ ! -f "${APP_DIR}/data/config.php" ]; then
    log "ERROR: ${APP_DIR}/data/config.php is missing after the image entrypoint ran; its install action did not execute."
    exit 1
  fi
  ensure_currency_list

  log "Applying runtime flags via seed_config.php..."
  if ! php "${SEED_CONFIG_SCRIPT}"; then
    log "ERROR: seed_config.php execution failed"
    exit 1
  fi

  if php "${APP_DIR}/clear_cache.php" 2>/dev/null; then
    log "Cache cleared successfully."
  else
    log "WARN: Cache clearing skipped or failed (non-critical)."
  fi

  chown -R "$WEB_OWNER" \
    "${APP_DIR}/data" "${APP_DIR}/custom" "${APP_DIR}/client/custom" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

  printf '%s\n' "$ESPOCRM_VERSION" > "$READY_MARKER"
  rmdir "$BOOT_LOCK" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error
  trap - EXIT TERM INT
else
  log "Init already done for ${ESPOCRM_VERSION} - skipping image init and seed."
  if [ ! -f "${APP_DIR}/bootstrap.php" ]; then
    log "ERROR: ${APP_DIR}/bootstrap.php is missing despite the ready marker."
    exit 1
  fi
fi

mkdir -p "$SESSION_DIR"
chown "$WEB_OWNER" "$SESSION_DIR" 2>/dev/null || true  # nocheck: shell-or-true -- grandfathered: worked in practice; TODO: sharpen to catch only the exact tolerated error

stream_espo_log() {
  while :; do
    _log_today="${LOG_DIR}/${LOG_STEM}-$(date +%F).log"
    tail -F -n +1 "$_log_today" 2>/dev/null &
    _tail_pid=$!
    while [ "$_log_today" = "${LOG_DIR}/${LOG_STEM}-$(date +%F).log" ]; do
      sleep 60
    done
    kill "$_tail_pid" 2>/dev/null
  done
}
stream_espo_log &

if [ "$#" -gt 0 ]; then
  log "Exec CMD: $*"
  exec "$@"
fi

for cmd in apache2-foreground httpd-foreground php-fpm php-fpm8.3 php-fpm8.2 supervisord; do
  if command -v "$cmd" >/dev/null 2>&1; then
    log "Starting: $cmd"
    case "$cmd" in
      php-fpm|php-fpm8.*) exec "$cmd" -F ;;
      supervisord)        exec "$cmd" -n ;;
      *)                  exec "$cmd" ;;
    esac
  fi
done

log "No known server command found; tailing to keep container alive."
exec tail -f /dev/null
