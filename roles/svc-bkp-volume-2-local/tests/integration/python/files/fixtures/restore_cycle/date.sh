#!/usr/bin/env bash
if [[ "$1" == "-d" ]]; then
    exec /usr/bin/env -i PATH=/usr/bin:/bin date "$@"
fi
cat "${STUB_WORKDIR}/clock" 2>/dev/null || echo 0
