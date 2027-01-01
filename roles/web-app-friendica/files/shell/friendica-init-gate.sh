#!/bin/sh
set -eu

APP_DIR="/var/www/html"
VOLUME_VERSION_FILE="$APP_DIR/VERSION"
INIT_LOCK="$APP_DIR/friendica-init-sync.lock"
config_file="${FRIENDICA_CONFIG_FILE:?FRIENDICA_CONFIG_FILE env missing}"
config_dir="${config_file%/*}"

# Exception: Friendica still reads its two older config files, and a repeated copy deletes what a person added beside the release.
is_installed() {
  [ -s "$config_file" ] || [ -s "$APP_DIR/config/local.ini.php" ] || [ -s "$APP_DIR/.htconfig.php" ]
}

slot="${TASK_SLOT:-1}"
case "$slot" in
  ''|*[!0-9]*) slot=1 ;;
esac

if [ "$slot" -ne 1 ]; then
  while true; do
    if [ -f "$VOLUME_VERSION_FILE" ] && [ -f "$config_file" ] \
      && ( exec 9>"$INIT_LOCK"; flock -n 9 ); then
      break
    fi
    echo "Task slot ${slot}: waiting for a consistent Friendica installation..."
    sleep 10
  done
else
  if [ -d "$config_dir" ]; then
    find "$config_dir" -maxdepth 1 \( -name ldapauth.config.php -o -name zz-infinito-design.config.php \) \
      -type f -empty -delete
  fi
  if [ -f "$VOLUME_VERSION_FILE" ] && ! is_installed; then
    # Exception: upstream takes VERSION for proof of a finished first start, but rsync writes it before most of the release; the installer writes the config after the copy and before it touches the database.
    (
      flock 9
      if ! is_installed; then
        echo "$VOLUME_VERSION_FILE exists without $config_file: an earlier first start was cut short, so it is repeated." >&2
        rm -f "$VOLUME_VERSION_FILE" "$config_file"
      fi
    ) 9>"$INIT_LOCK"
  fi
fi

exec /entrypoint.sh "$@"
