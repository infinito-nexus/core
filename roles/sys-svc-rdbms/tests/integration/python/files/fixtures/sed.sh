#!/bin/sh
printf "%s\n" "$*" >> "${STUB_SED_LOG:?}"
exec "${STUB_REAL_SED:?}" "$@"
