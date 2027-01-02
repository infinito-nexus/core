#!/usr/bin/env bash
# Param $1: list of the certificates, the first field of a line is the file name
# Param $2: directory that gets every file of the list, each without content
set -euo pipefail

touch "$2/root-ca.pem"
while IFS='|' read -r name _; do
	touch "$2/${name}.pem" "$2/${name}-key.pem"
done <"$1"
