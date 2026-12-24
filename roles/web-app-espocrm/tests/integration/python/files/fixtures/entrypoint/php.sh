#!/bin/bash
# Param: $STUB_LOG        file every script call is appended to
# Param: $STUB_REAL_PATH  PATH without the stubs, where the real php runs code given with -r
# Param: $STUB_SEED_RC    exit code of seed_config.php
if [ "$1" = -r ]; then
	PATH="$STUB_REAL_PATH" exec php "$@"
fi
echo "php ${1##*/}" >>"$STUB_LOG"
case "$1" in */seed_config.php) exit "$STUB_SEED_RC" ;; esac
