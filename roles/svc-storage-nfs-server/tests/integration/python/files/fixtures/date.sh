#!/usr/bin/env bash
# Param: STUB_CLOCK  file holding the seconds the sleep stub moved the clock on
set -eu
cat "${STUB_CLOCK:?}"
