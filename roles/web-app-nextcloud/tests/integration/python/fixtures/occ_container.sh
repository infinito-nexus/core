#!/usr/bin/env bash
set -euo pipefail
case "$*" in
*user:info*)
	cat "$STUB_ROOT/info"
	grep -q '^{' "$STUB_ROOT/info"
	;;
*user:add* | *user:resetpassword*)
	call="$*"
	[[ "$call" == *" -e OC_PASS "* ]] || OC_PASS=""
	echo "${call#*occ } with ${OC_PASS}" >>"$STUB_ROOT/calls"
	[[ "$call" == *user:resetpassword* ]] || exit "$(cat "$STUB_ROOT/add_exit")"
	;;
*SHA=*) printf '%s' "$(sed -E 's/.*SHA=([0-9a-f]+).*/\1/' <<<"$*" | head -n 1)" >"$STUB_ROOT/marker" ;;
*) cat "$STUB_ROOT/marker" ;;
esac
