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

marker="/var/www/html/config/.admin_password_sha256"
declared_sha="$(printf '%s' "$OC_PASS" | sha256sum | cut -d' ' -f1)"

current_sha="$(container exec -u "$run_as" "$container" \
  sh -c "cat '$marker' 2>/dev/null || true")"

if [[ "$current_sha" == "$declared_sha" ]]; then
  echo "[UNCHANGED] Administrator password already matches the declared one."
  exit 0
fi

write_marker() {
  if ! container exec -u "$run_as" -e "SHA=$declared_sha" "$container" \
    sh -c "printf '%s' \"\$SHA\" > '$marker'"; then
    echo "[FAIL] Password was set but the marker could not be written." >&2
    exit 1
  fi
}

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
