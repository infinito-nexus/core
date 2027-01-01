#!/bin/bash
# Arguments:
#   $1  a database of a central engine
# Output: the database as SQL that its owner may run in a database of any name,
#         without a transaction around a whole table
set -euo pipefail

exec mariadb-dump --user=root --single-transaction --skip-no-autocommit --routines --triggers --events "$1"
