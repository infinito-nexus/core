#!/usr/bin/env bash
# Param: STUB_LOG     file that receives one line per event
# Param: STUB_UP      named pipe that gets a line once it is as ready as it gets
# Param: STUB_HOME    home its ready marker lands in, empty for no marker
# Param: STUB_CRASH   exit status it ends with at once, empty to run until TERM
set -eu
trap 'echo "llmster stopped" >>"${STUB_LOG}"; kill "${life}"; exit 0' TERM
while [ "$1" != "--start-timestamp" ]; do
	shift
done
if [ -n "${STUB_HOME?}" ]; then
	mkdir -p "${STUB_HOME}"
	touch "${STUB_HOME}/.ready-$2"
fi
tail --pid=$$ -f /dev/null &
life=$!
echo up >"${STUB_UP:?}"
if [ -n "${STUB_CRASH?}" ]; then
	kill "${life}"
	exit "${STUB_CRASH}"
fi
wait "${life}"
