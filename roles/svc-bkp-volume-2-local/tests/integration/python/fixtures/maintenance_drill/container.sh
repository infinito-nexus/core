#!/usr/bin/env bash
if [[ "$*" == *" -a "* ]]; then
    echo "stalwart_webmail exited Exited (1) 3 seconds ago"
    exit 0
fi
calls="${FAKE_DIR}/container-calls"
echo x >>"${calls}"
if (( $(wc -l <"${calls}") > 1 )) && [[ "${FAKE_DROP}" == "yes" ]]; then
    echo a
else
    printf 'a\nb\n'
fi
