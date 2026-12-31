#!/bin/sh
# Param $1: main domain the network has in the database
# Param $2: base URL it gets, without a slash at its end
# Param $3: folder of WordPress
set -eu

replace() {
	wp search-replace "$1" "$2" --network --precise --skip-columns=guid --report-changed-only --url="${old}" --path="${html}"
}

old="$1" base="$2" html="$3"
replace "http://${old}" "${base}"
replace "https://${old}" "${base}"
replace "${old}" "${base#*://}"
