#!/usr/bin/env bash
case "$1" in
    is-active)
        calls="${FAKE_DIR}/active-calls"
        echo x >>"${calls}"
        if (( $(wc -l <"${calls}") > 2 )) && [[ "${FAKE_DROP}" != "yes" ]]; then
            echo inactive
        else
            echo active
        fi
        ;;
    show) printf 'Result=exit-code\nExecMainStatus=1\n' ;;
esac
