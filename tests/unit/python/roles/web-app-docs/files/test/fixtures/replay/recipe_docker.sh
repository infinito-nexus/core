#!/usr/bin/env bash
printf "%s" "${@: -1}" >"${RECIPE_SCRIPT}"
