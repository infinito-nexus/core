#!/bin/sh
[ "$1 $2 $4" = "-t nat PREROUTING" ] || exit 2
action="$3"
shift 4
touch "$FAKE_RULES"
case "$action" in
-A) printf '%s\n' "$*" >>"$FAKE_RULES" ;;
-D)
	line="$(grep -nxF -- "$*" "$FAKE_RULES" | head -n 1 | cut -d: -f1)"
	[ -n "$line" ] || exit 255
	sed -i "${line}d" "$FAKE_RULES"
	;;
-L) cat "$FAKE_RULES" ;;
*) exit 2 ;;
esac
