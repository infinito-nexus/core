#!/bin/sh
# Param: $1  strip_require_dev.php; every other script fails
# Param: $2  composer.json below the working directory, which gets the mark `stripped`
[ "${1##*/}" = strip_require_dev.php ] && [ -f "$2" ] && : >stripped
