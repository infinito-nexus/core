#!/usr/bin/env bash
rows() {
    tr ',' '\n' <<<"${STUB_CONTAINERS}" | sed '/^$/d'
}
dies_at() {
    local own="STUB_DIES_AT_${1^^}"
    echo "${!own-${STUB_DIES_AT:-}}"
}
exit_code_of() {
    local own="STUB_ENDS_WITH_${1^^}"
    echo "${!own-1}"
}
record_events() {
    local now since name at
    now="$(date +%s)"
    since="$(cat "${STUB_WORKDIR}/since")"
    for name in $(rows | cut -d'|' -f1); do
        echo "${name} start 0 <no value>"
        for at in $(dies_at "${name}"); do
            echo "${name} die ${at} $(exit_code_of "${name}")"
            echo "${name} start $((at + STUB_PAUSE_S)) <no value>"
        done
    done | sort -s -n -k3 | awk -v since="${since}" -v now="${now}" '$3 >= since && $3 <= now' >"${STUB_WORKDIR}/events"
}
state_by_the_clock() {
    local now at status=running restarts=0 started=0
    now="$(date +%s)"
    for at in $(dies_at "$1"); do
        if (( at > now )); then
            break
        fi
        restarts=$((restarts + 1))
        status=restarting
        if (( now >= at + STUB_PAUSE_S )); then
            status=running
            started=$((at + STUB_PAUSE_S))
        fi
    done
    echo "${status} 0 ${restarts} @${started}"
}
case "$1" in
    info)
        echo inactive
        ;;
    ps)
        if [[ "$*" == *working_dir* ]]; then
            rows | awk -F'|' -v dir="${STUB_WORKDIR}" '{ print $1 "|" $2 "|" dir }'
        else
            rows | awk -F'|' '{ print $1 "|" $2 }'
        fi
        ;;
    inspect)
        if [[ "$4" != "-f" ]]; then
            exit 1
        fi
        case "$5" in
            *Mounts*) rows | awk -F'|' -v name="$6" '$1 == name { print $3 }' ;;
            *NetworkSettings*) echo "net " ;;
            *Config.Env*) echo "${STUB_ENV:-}" ;;
            *ExitCode*RestartCount*)
                until [[ -s "${STUB_WORKDIR}/since" ]]; do :; done
                if [[ -n "$(dies_at "$6")" ]]; then
                    record_events
                    state_by_the_clock "$6"
                else
                    echo "${STUB_STATE:-running 0} ${STUB_RESTARTS:-0} @0"
                fi
                ;;
            *RestartCount*) state_by_the_clock "$6" | cut -d' ' -f3 ;;
            *ExitCode*)
                health="${STUB_HEALTH:-healthy}"
                if [[ "$6" == "${STUB_LATE:-}" ]]; then
                    health=starting
                    if (( $(date +%s) >= STUB_LATE_S )); then
                        health=healthy
                    fi
                fi
                echo "running 0 ${health}"
                ;;
            *State.Status*) echo exited ;;
            *) exit 64 ;;
        esac
        ;;
    events)
        if [[ -n "${STUB_LAST_EXIT:-}" ]]; then
            echo "loki die 1 1"
            echo "loki die 2 ${STUB_LAST_EXIT}"
        fi
        ln -s "$(readlink "/proc/$$/fd/1")" "${STUB_WORKDIR}/events"
        since="$(sed -n 's/.* --since \([0-9]*\) .*/\1/p' <<<"$*")"
        echo "${since:-$(date +%s)}" >"${STUB_WORKDIR}/since"
        if [[ -n "${STUB_EVENTS_STAY_S:-}" ]]; then
            exec /usr/bin/env -i PATH=/usr/bin:/bin sleep "${STUB_EVENTS_STAY_S}"
        fi
        ;;
    run)
        src="${4#*src=}"
        echo "STUB-EMPTIED ${src%%,*}"
        ;;
    volume)
        ;;
    image)
        [[ -z "${STUB_IMAGE_MISSING}" ]]
        ;;
    pull)
        echo STUB-PULLED >&2
        if [[ -n "${STUB_PULL_FAILS_FIRST:-}" ]]; then
            echo pulled >>"${STUB_WORKDIR}/pulls"
            (( $(wc -l <"${STUB_WORKDIR}/pulls") > STUB_PULL_FAILS_FIRST ))
        else
            [[ -z "${STUB_PULL_FAILS}" ]]
        fi
        ;;
    *)
        exit 64
        ;;
esac
