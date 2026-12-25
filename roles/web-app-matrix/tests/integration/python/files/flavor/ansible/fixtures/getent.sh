#!/bin/sh
# Param: $STUB_KNOWN_HOST  the only name that resolves
[ "$1 $2" = "hosts $STUB_KNOWN_HOST" ] || exit 2
echo "172.30.0.3      $2 $2.local"
echo "172.31.0.3      $2"
