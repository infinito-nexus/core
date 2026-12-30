#!/bin/sh
[ -e "$SITE/wp-includes/version.php" ] || exit 1
shift
while [ "$1" != wordpress ]; do shift; done
shift
exec "$@"
