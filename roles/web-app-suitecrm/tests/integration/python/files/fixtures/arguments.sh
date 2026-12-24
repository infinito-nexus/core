#!/usr/bin/env bash
# Param STUB_PHP_LOG: receives every argument on a line of its own
printf '%s\n' "$@" >> "${STUB_PHP_LOG:?}"
