#!/usr/bin/env bash
if [[ -n "${STUB_FAIL:-}" ]]; then
    exit 1
fi
rows() {
    tr ',' '\n' <<<"${STUB_CONTAINERS:-}" | sed '/^$/d'
}
if [[ "$*" == "volume ls -q" ]]; then
    tr ',' '\n' <<<"${STUB_VOLUMES}" | sed '/^$/d'
elif [[ "$1 $2 $3" == "ps -q --filter" && "$#" == 4 ]]; then
    rows | awk -F'|' -v volume="${4#volume=}" '$2 == volume { print $1 }'
elif [[ "$1 $2 $3 $4 $5" == "inspect --type container --format {{.Config.Image}}" ]]; then
    shift 5
    for id in "$@"; do
        rows | awk -F'|' -v id="${id}" '$1 == id { print $3 }'
    done
else
    exit 64
fi
