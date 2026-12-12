#!/usr/bin/env bash
MATOMO_PERFORMANCE_VARIANTS="$1"
last_variant="${MATOMO_PERFORMANCE_VARIANTS##*,}"
printf '%s' "${last_variant}"
