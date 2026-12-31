#!/usr/bin/env bash
set -euo pipefail

# Usage:
#   realign_admin_password.sh <container> <run_as_user> <admin_username> <occ_path>
#   stdin: the declared password on its first line, exported as OC_PASS.
#
# Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr.

container="${1:-}"
run_as="${2:-}"
admin_user="${3:-}"
occ="${4:-}"

if [[ -z "$container" || -z "$run_as" || -z "$admin_user" || -z "$occ" ]]; then
  echo "Usage: $0 <container> <run_as_user> <admin_username> <occ_path>" >&2
  exit 2
fi

IFS= read -r OC_PASS || :  # nocheck: shell-or-true -- read returns 1 on a last line without a newline; the next line rejects an empty value
: "${OC_PASS:?[FAIL] refusing to set an empty administrator password}"
export OC_PASS

marker="/var/www/html/config/.admin_password_hash"
unsalted_marker="/var/www/html/config/.admin_password_sha256"

run_php() {
  container exec -u "$run_as" -e OC_PASS "$container" php -r "$1" -- "$marker"
}

marker_matches() {
  # shellcheck disable=SC2016
  run_php 'exit(is_file($argv[1]) && password_verify(getenv("OC_PASS"), file_get_contents($argv[1])) ? 0 : 1);'
}

unsalted_marker_matches() {
  local stored
  stored="$(container exec -u "$run_as" "$container" \
    sh -c "cat '$unsalted_marker' 2>/dev/null || true")"
  [[ "$stored" == "$(printf '%s' "$OC_PASS" | sha256sum | cut -d' ' -f1)" ]]
}

write_marker() {
  # shellcheck disable=SC2016
  if ! run_php 'umask(0077); exit(file_put_contents($argv[1], password_hash(getenv("OC_PASS"), PASSWORD_ARGON2ID)) ? 0 : 1);' ||
    ! container exec -u "$run_as" "$container" rm -f "$unsalted_marker"; then
    echo "[FAIL] The marker of the administrator password could not be written." >&2
    exit 1
  fi
}

if marker_matches; then
  echo "[UNCHANGED] Administrator password already matches the declared one."
  exit 0
fi

if unsalted_marker_matches; then
  write_marker
  echo "[UNCHANGED] Administrator password already matches; its marker is salted now."
  exit 0
fi

if ! info="$(container exec -u "$run_as" "$container" \
  php "$occ" user:info "$admin_user" --output=json 2>&1)"; then
  if [[ "$info" != *"user not found"* ]]; then
    echo "[FAIL] occ user:info failed for '$admin_user': $info" >&2
    exit 1
  fi
  if ! output="$(container exec -u "$run_as" -e OC_PASS "$container" \
    php "$occ" user:add --password-from-env --group=admin "$admin_user" 2>&1)"; then
    echo "[FAIL] occ user:add failed for '$admin_user': $output" >&2
    exit 1
  fi
  write_marker
  echo "[CHANGED] Administrator '$admin_user' was missing and is created with the declared password."
  exit 0
fi

backend="$(printf '%s' "$info" | sed -n 's/.*"backend":"\([^"]*\)".*/\1/p')"
if [[ -z "$backend" ]]; then
  echo "[FAIL] occ user:info for '$admin_user' names no backend: $info" >&2
  exit 1
fi

if [[ "$backend" != "Database" ]]; then
  echo "[UNCHANGED] The $backend backend owns the password of '$admin_user'; occ cannot reset it."
  exit 0
fi

if ! output="$(container exec -u "$run_as" -e OC_PASS "$container" \
  php "$occ" user:resetpassword --password-from-env "$admin_user" 2>&1)"; then
  echo "[FAIL] occ user:resetpassword failed for '$admin_user': $output" >&2
  exit 1
fi

write_marker

echo "[CHANGED] Administrator password did not match the declared one, and does now."
