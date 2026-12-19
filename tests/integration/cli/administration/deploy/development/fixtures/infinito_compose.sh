#!/usr/bin/env bash
# Param: the arguments of infinito_compose, run from the checkout root.
# shellcheck source=/dev/null
source scripts/meta/compose.sh
infinito_compose "$@"
