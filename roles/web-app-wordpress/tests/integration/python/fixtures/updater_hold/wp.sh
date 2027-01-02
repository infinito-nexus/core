#!/bin/sh
cat >/dev/null
echo asked >>"$SITE/../asked"
[ -z "$FINISHES_AS" ] || printf %s "$FINISHES_AS" >"$SITE/wp-includes/version.php"
[ -z "$BREAKS_WITH" ] || {
	echo "$BREAKS_WITH" >&2
	exit 1
}
[ "$(wc -l <"$SITE/../asked")" -gt "$BUSY_FOR" ] || {
	echo '[FAIL] running' >&2
	exit 1
}
[ -e "$SITE/wp-includes/added.php" ] || exit 255
echo '[CHANGED] locked'
