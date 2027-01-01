#!/bin/sh
# Param: $CONNECTED_WORKER the worker that answers over the broker, empty for none
# Param: $@ the command line of celery, with --destination <worker>
while [ "$1" != --destination ]; do shift; done
[ "$2" = "$CONNECTED_WORKER" ] || exit 69
