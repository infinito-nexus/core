#!/bin/sh
# Env: SEEN - file it writes its name into
# Env: CONFIG_ENDS - status it ends with, 0 for one that changes owners last
[ "$CONFIG_ENDS" = 0 ] || exit "$CONFIG_ENDS"
echo config >>"$SEEN"
chown -R prosody "$SEEN"
