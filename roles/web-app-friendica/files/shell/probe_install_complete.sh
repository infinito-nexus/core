#!/bin/sh
# Param: $1 Friendica application directory inside the container (the html volume).
# Param: $2 Friendica config file the installer writes.
# Exit: 0 once the upstream entrypoint released friendica-init-sync.lock after its copy,
#   install or upgrade; 1 with the pending step on stderr otherwise.
set -eu

app_dir="$1"
config_file="$2"
init_lock="$app_dir/friendica-init-sync.lock"

for required in "$app_dir/VERSION" "$config_file" "$init_lock"; do
  if [ ! -f "$required" ]; then
    echo "Friendica entrypoint has not produced $required yet" >&2
    exit 1
  fi
done

exec 9<"$init_lock"
if ! flock -n -s 9; then
  echo "Friendica entrypoint still holds $init_lock (copy, install or upgrade running)" >&2
  exit 1
fi
