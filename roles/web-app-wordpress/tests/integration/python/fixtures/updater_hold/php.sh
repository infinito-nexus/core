#!/bin/sh
shift
for core; do
	cat "$core/wp-includes/version.php"
	echo
done
