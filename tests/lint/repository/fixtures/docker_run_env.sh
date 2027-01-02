#!/usr/bin/env bash
set -euo pipefail

while (($#)); do
	if [[ "$1" == "-e" ]]; then
		shift
		if [[ "$1" == *=* ]]; then
			echo "$1"
		elif [[ -v "$1" ]]; then
			echo "$1=${!1}"
		fi
	fi
	shift
done
