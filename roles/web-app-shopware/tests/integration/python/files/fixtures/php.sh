#!/bin/sh
# Param STUB_SHOP: folder of the shop: `console` holds one line per console command,
#   `tables` exists once the database is filled, `version` is the recorded version.
# Param STUB_IMAGE_VERSION: version of the code in the image.
# Param STUB_BROKEN_PROGRAM: text of the `php -r` program that breaks off, empty for none.
# Param STUB_BROKEN_COMMAND: console command that fails, empty for none.
# Param STUB_FAILURES: how often it fails before it succeeds.
set -eu
[ "$1" != -d ] || shift 2
if [ "$1" = -r ]; then
	if [ -n "${STUB_BROKEN_PROGRAM?}" ]; then
		case "$2" in *"$STUB_BROKEN_PROGRAM"*) exit 1 ;; esac
	fi
	case "$2" in
	*information_schema*) [ ! -e "${STUB_SHOP:?}/tables" ] || exit 100 ;;
	*InstalledVersions*) printf '%s' "${STUB_IMAGE_VERSION:?}" ;;
	*random_bytes*) echo random ;;
	esac
	exit
fi
shift
echo "$*" >>"${STUB_SHOP:?}/console"
[ "$1" != system:install ] || touch "$STUB_SHOP/tables"
if [ "$1" = "${STUB_BROKEN_COMMAND?}" ]; then
	[ "$(grep -c "^$1" "$STUB_SHOP/console")" -gt "${STUB_FAILURES:?}" ]
fi
case "$1" in
system:config:set) printf '%s' "$3" >"$STUB_SHOP/version" ;;
system:config:get) [ ! -e "$STUB_SHOP/version" ] || cat "$STUB_SHOP/version" ;;
user:change-password) cat >/dev/null ;;
esac
