#!/bin/sh
if [ "$2" = tinker ]; then
	test -w "${HOME:?tinker has no folder for its settings}"
	exit
fi
[ "$2" = install ] || exit 0
[ -z "$PHP_FAILS" ] || exit 1
echo "installed by artisan"
