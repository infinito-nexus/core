#!/bin/bash
# Arguments:
#   $1  a database of a central engine
#   $2  a query
# Output: its answer
set -euo pipefail

exec mariadb --user=root --batch --raw --skip-column-names --database="$1" --execute="$2"
