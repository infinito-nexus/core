#!/bin/sh
set -eu
printf '%s\n' "$*" | tr '\n' ' ' >>"$FAKE_LOG"
echo >>"$FAKE_LOG"
project="$FAKE_LOG.project"
case "$1 $2" in
"pull "*) ;;
"image save") : >"$4" ;;
"inspect "*) echo "$FAKE_RUNTIME" ;;
"exec "*)
	cat >/dev/null
	printf '\n%s' "$FAKE_ANSWER"
	;;
"compose -f")
	registration="$(dirname "$3")/state/.runner"
	case "$*" in
	*" --wait "*) [ -s "$registration" ] || echo '{"id": 7}' >"$registration" ;;
	esac
	if [ ! -e "$project" ]; then
		echo " Container runner Created" >&2
	elif cmp -s "$3" "$project"; then
		echo " Container runner Running" >&2
	else
		echo " Container runner Recreated" >&2
	fi
	cp "$3" "$project"
	;;
"compose -p")
	[ ! -e "$project" ] || echo " Container runner Removed" >&2
	rm -f "$project"
	;;
*) exit 64 ;;
esac
