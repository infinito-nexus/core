#!/bin/bash
# Arguments:
#   $1  the checksum of the SQL
#   $2  the database of a central engine that is replaced
#   $3  the name of the new database until swap/central/mariadb.sh runs
#   $4  the name of the one that takes the old tables until they are gone
#   $5  the query that tells whether the owner is an administrator, and the
#       statements that turn a session into one of the owner in @place
#   $6  the query for the statements that make the new database
#   $7  the query for the statements that remove what a restore left
# Input: the SQL, which runs as the owner and reaches no other database
set -euo pipefail

checksum="$1" database="$2" fresh="$3" replaced="$4" own="$5" prepare="$6" leftovers="$7"

ask() {
    mariadb --user=root --batch --raw --skip-column-names --binary-mode --skip-reconnect --sandbox \
        --init-command="SET @database = '${database}', @fresh = '${fresh}', @replaced = '${replaced}', @place = '${fresh}'"
}

follow() {
    local statements
    statements="$(ask <<<"$1")"
    ask <<<"${statements}"
}

clean_up() {
    follow "${leftovers}" >&2
}

mariadb --defaults-group-suffix=-writer --user=root --execute='DO 0'
said="$(ask <<<"${own}")"
if [[ "${said}" != *$'\t'* || "${said}" == *$'\n'* ]]; then
    echo "the database ${database} does not belong to exactly one login" >&2
    exit 1
fi
if [[ "${said%%$'\t'*}" != 0 ]]; then
    echo "an administrator owns the database ${database}, and SQL of a backup never runs with such a login" >&2
    exit 1
fi
trap clean_up EXIT
clean_up
follow "${prepare}"

sum="$({ { tee /dev/fd/3 | sha256sum >&4; } 3>&1 | { printf '%s\n' "${said#*$'\t'}" && cat; } | ask >/dev/null; } 4>&1)"
if [[ "${sum%% *}" != "${checksum}" ]]; then
    echo "the SQL did not arrive complete" >&2
    exit 1
fi
trap - EXIT
