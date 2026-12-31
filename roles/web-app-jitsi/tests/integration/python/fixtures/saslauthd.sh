#!/bin/sh
# Env: SEEN - file it writes its name and its settings into
# Env: SASLAUTHD_ENDS - status it ends with
# Param: $4 - the file with its settings
echo "saslauthd $(cat "$4")" >>"$SEEN"
exit "$SASLAUTHD_ENDS"
