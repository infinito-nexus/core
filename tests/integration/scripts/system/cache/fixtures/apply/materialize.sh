#!/usr/bin/env bash
pin_sh="$1"
shift
# shellcheck source=/dev/null
source "$pin_sh"
cache_pin_materialize "$1" && echo "$CACHE_PIN_CHECKOUT"
