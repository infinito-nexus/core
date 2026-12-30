#!/bin/sh
# Param: STUB_ROOT/live.ldif - cn=config the standalone slapd answers; without it the server does not answer
set -eu
[ "$1" = exec ]
exec cat "${STUB_ROOT}/live.ldif"
