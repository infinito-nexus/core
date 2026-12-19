#!/usr/bin/env bash
# Param: each argument one step run from the checkout root: "load" sources
#   scripts/meta/env/load.sh, "KEY=VALUE" exports it. The environment after
#   the last step is printed NUL-separated.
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
env -0
