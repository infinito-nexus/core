#!/bin/sh
while [ "$1" != tar ]; do shift; done
exec "$@"
