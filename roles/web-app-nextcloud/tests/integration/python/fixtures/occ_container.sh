#!/usr/bin/env bash
set -euo pipefail
[[ "$*" == *" -e OC_PASS "* ]] || OC_PASS=""
case "$*" in
*user:info*)
	cat "$STUB_ROOT/info"
	grep -q '^{' "$STUB_ROOT/info"
	;;
*user:add* | *user:resetpassword*)
	call="$*"
	echo "${call#*occ } with ${OC_PASS}" >>"$STUB_ROOT/calls"
	[[ "$call" == *user:resetpassword* ]] || exit "$(cat "$STUB_ROOT/add_exit")"
	;;
*password_verify*) [[ "$(cat "$STUB_ROOT/marker")" == "salted ${OC_PASS}" ]] ;;
*password_hash*) printf 'salted %s' "${OC_PASS}" >"$STUB_ROOT/marker" ;;
*"rm -f "*) : >"$STUB_ROOT/unsalted" ;;
*) cat "$STUB_ROOT/unsalted" ;;
esac
