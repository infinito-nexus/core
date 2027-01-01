#!/usr/bin/env bash
rows() {
    tr ',' '\n' <<<"${STUB_CONTAINERS}" | sed '/^$/d'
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
                until [[ -e "${STUB_WORKDIR}/events" ]]; do :; done
                echo "running 0 ${STUB_RESTARTS}"
                ;;
            *RestartCount*) echo 0 ;;
            *ExitCode*) echo "running 0 ${STUB_HEALTH:-healthy}" ;;
            *State.Status*) echo exited ;;
            *) exit 64 ;;
        esac
        ;;
    events)
        if [[ -n "${STUB_LAST_EXIT:-}" ]]; then
            echo "loki 1"
            echo "loki ${STUB_LAST_EXIT}"
        fi
        touch "${STUB_WORKDIR}/events"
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
