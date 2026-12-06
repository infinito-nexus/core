#!/usr/bin/env bash
# Param: $1 the PKGBUILD whose depends array is printed, one entry per line.
# shellcheck source=/dev/null
source "$1"
# shellcheck disable=SC2154
printf "%s\n" "${depends[@]}"
