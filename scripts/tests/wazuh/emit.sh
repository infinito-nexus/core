#!/bin/sh
# Args:
#   $1  mode: paced (one line, then a pause of $4 seconds), rate ($4 lines per second) or fast (all lines at once)
#   $2  marker each line starts with, followed by seq=<n>
#   $3  number of lines
#   $4  seconds between lines for paced, lines per second for rate, unused for fast

set -eu

mode="$1"
mark="$2"
count="$3"

case "${mode}" in
fast)
	seq 1 "${count}" | sed "s/^/${mark} seq=/"
	;;
paced)
	i=1
	while [ "${i}" -le "${count}" ]; do
		echo "${mark} seq=${i}"
		i=$((i + 1))
		sleep "$4"
	done
	;;
rate)
	i=1
	while [ "${i}" -le "${count}" ]; do
		end=$((i + $4 - 1))
		if [ "${end}" -gt "${count}" ]; then
			end="${count}"
		fi
		seq "${i}" "${end}" | sed "s/^/${mark} seq=/"
		i=$((end + 1))
		sleep 1
	done
	;;
*)
	echo "unknown mode ${mode}" >&2
	exit 2
	;;
esac
