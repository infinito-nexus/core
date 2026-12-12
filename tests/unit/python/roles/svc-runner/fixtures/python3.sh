#!/usr/bin/env bash
printf "%s\n" "${PWD}" "${PYTHONPATH:-}" "$@" >> "${STUB_LOG}"
