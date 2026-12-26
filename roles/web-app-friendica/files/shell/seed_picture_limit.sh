#!/bin/sh
# Param: $1 picture size limit in bytes; run in the Friendica application directory.
set -eu

limit="$1"
shipped="$(php -r 'require "vendor/autoload.php"; echo (require "static/settings.config.php")["system"]["maximagesize"];')"
: "${shipped:?Friendica ships no maximagesize}"
held="$(bin/console config system maximagesize)"

if [ "$limit" = "$shipped" ] || ! printf '%s\n' "$held" | grep -Fqx "system.maximagesize => $shipped"; then
  exit 0
fi

stored="$(bin/console config system maximagesize "$limit")"
printf '%s\n' "$stored"
printf '%s\n' "$stored" | grep -Fqx "system.maximagesize <= $limit"
