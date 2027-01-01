#!/bin/bash
# Arguments:
#   $1  the database of a central engine that is replaced
#   $2  the name of the new one, which replay/central/mariadb.sh filled
#   $3  the name of the one that takes the old tables until they are gone
#   $4  the query that tells whether the owner is an administrator, and the
#       statements that turn a session into one of the owner in @place
#   $5  the query for the views of @place
#   $6  the query that tells where the tables lie, once no exchange is under way
#   $7  the query for the statements that put the new tables into the place of
#       the old ones
#   $8  the query for the statements that remove what a restore left
# Output: nothing. When the tables could not move, the old ones stay with their
#   triggers and views
set -euo pipefail

database="$1" fresh="$2" replaced="$3" own="$4" views="$5" tables="$6" swap="$7" leftovers="$8"

ask() {
    mariadb --user=root --batch --raw --skip-column-names --binary-mode --skip-reconnect --sandbox \
        --init-command="SET @patience = 30, @database = '${database}', @fresh = '${fresh}', @replaced = '${replaced}', @place = '${1:-${database}}'"
}

follow() {
    local statements
    statements="$(ask <<<"$1")"
    ask <<<"${statements}"
}

triggers_of() {
    mariadb-dump --user=root --no-data --no-create-info --skip-lock-tables --triggers --add-drop-trigger "${@:2}" "$1"
}

views_of() {
    local listed names
    listed="$(ask "$1" <<<"${views}")" || return
    [[ -n "${listed}" ]] || return 0
    mapfile -t names <<<"${listed}"
    mariadb-dump --user=root --no-data --skip-lock-tables --skip-triggers "${@:2}" -- "$1" "${names[@]}"
}

as_owner() {
    { printf '%s\n' "${@:2}" "${said#*$'\t'}" && cat "$1"; } | ask >/dev/null
}

put_back() {
    local now
    now="$(ask <<<"${tables}")" || now=""
    case "${now}" in
        "${before}")
            if as_owner "${code}/old" 'SET SESSION lock_wait_timeout = @patience;'; then
                echo "the tables of ${database} did not move, and its triggers and views are back" >&2
            else
                echo "the tables of ${database} did not move, but its triggers and views are missing" >&2
            fi
            ;;
        1*) echo "the new tables of ${database} are in place without their triggers and views" >&2 ;;
        *) echo "nobody can say whether the tables of ${database} moved, and its triggers and views may be missing" >&2 ;;
    esac
}

code="$(mktemp -d)"
clean_up() {
    rm -rf -- "${code}"
}
trap clean_up EXIT

mariadb --defaults-group-suffix=-writer --user=root --execute='DO 0'
said="$(ask <<<"${own}")"
before="$(ask <<<"${tables}")"
unread=""
{
    triggers_of "${database}" --force || unread=yes
    views_of "${database}" --force || unread=yes
} >"${code}/old"
[[ -z "${unread}" ]] || echo "a trigger or view of ${database} cannot be read, and stays away when the tables do not move" >&2
triggers_of "${fresh}" --routines --events >"${code}/new"
views_of "${fresh}" >>"${code}/new"
trap '' TERM
trap 'put_back; clean_up' EXIT
follow "${swap}"
trap clean_up EXIT
as_owner "${code}/new"
trap - TERM
follow "${leftovers}"
