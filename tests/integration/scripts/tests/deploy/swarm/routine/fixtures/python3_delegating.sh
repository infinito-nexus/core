#!/usr/bin/env bash
cd "${STUB_REPO}" || exit
exec "${STUB_PYTHON}" "$@"
