#!/bin/bash
# Param: $STUB_LOG        file every wait of the boot is appended to
# Param: $STUB_WAITS      number of waits after which $STUB_READY appears
# Param: $STUB_READY      ready marker another replica writes
# Param: $STUB_REAL_PATH  PATH without the stubs, for the log follower that keeps sleeping
if [ "$1" = 60 ]; then
	PATH="$STUB_REAL_PATH" exec sleep 60
fi
echo wait >>"$STUB_LOG"
if [ "$(grep -c '^wait$' "$STUB_LOG")" = "$STUB_WAITS" ]; then
	echo "$ESPOCRM_VERSION" >"$STUB_READY"
fi
