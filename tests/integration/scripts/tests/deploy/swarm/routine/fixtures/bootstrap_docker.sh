#!/usr/bin/env bash
printf 'docker %s\n' "$*" >>"${STUB_LOG}"
if [ "$1" = network ] && [ "$2" = inspect ]; then
	echo 10.47.0.0/24
fi
exit 0
