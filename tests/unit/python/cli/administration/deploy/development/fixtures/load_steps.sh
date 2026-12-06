#!/usr/bin/env bash
# Param: each argument one step run from the checkout root: "load" sources
#   scripts/meta/env/load.sh, "KEY=VALUE" exports it.
# Param: SHOWN_KEYS the keys printed afterwards, one KEY=VALUE line each.
load() {
  # shellcheck source=/dev/null
  source scripts/meta/env/load.sh
}
for step in "$@"; do
  if [ "$step" = load ]; then
    load
  else
    export "${step?}"
  fi
done
for key in $SHOWN_KEYS; do
  printf '%s=%s\n' "$key" "${!key:-}"
done
