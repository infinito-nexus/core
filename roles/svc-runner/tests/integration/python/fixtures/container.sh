#!/usr/bin/env bash
printf "%s\n" "$*" >> "${STUB_LOG:?}"
if [[ "$1" == "inspect" ]]; then echo running; exit 0; fi
if [[ "$1 $2" == "exec -i" ]]; then cat > "${STUB_LOG}.stdin"; exit 0; fi
if [[ "$1" == "exec" && "$3" == "test" && "$4" == "-d" ]]; then
    if grep -qxF -- "$5" "${STUB_MISSING:?}"; then exit 1; fi
fi
exit 0
