#!/bin/sh
cat >/dev/null
shift
for core; do
	cat "$core/wp-includes/version.php"
	echo
done
