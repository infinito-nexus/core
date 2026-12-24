#!/bin/bash
# Param: $STUB_LOG      file every call is appended to
# Param: $STUB_APP      application root the image fills
# Param: $STUB_INIT_RC  exit code of the install or upgrade
lock=free
cache=gone
[ ! -d "$STUB_APP/data/.infinito-espocrm-boot.lock.d" ] || lock=held
[ ! -d "$STUB_APP/data/cache" ] || cache=kept
echo "image init, lock $lock, cache $cache" >>"$STUB_LOG"
[ "$STUB_INIT_RC" = 0 ] || exit "$STUB_INIT_RC"
touch "$STUB_APP/bootstrap.php" "$STUB_APP/data/config.php"
