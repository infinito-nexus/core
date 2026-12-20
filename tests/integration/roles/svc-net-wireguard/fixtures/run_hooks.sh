#!/usr/bin/env bash
# Param: $1 - rendered wg-quick interface file.
# Param: $2... - the hook keys to run, in order, as wg-quick runs them.
set -u
conf="$1"
shift
for key in "$@"; do
  while IFS= read -r command; do
    if ! bash -c "${command}" >/dev/null 2>&1; then
      printf '%s %s\n' "${key}" "${command}"
    fi
  done < <(sed -n "s/^${key}[[:space:]]*=[[:space:]]*//p" "${conf}")
done
