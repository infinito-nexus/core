#!/bin/sh
# Param: STUB_PORT - port of the server that answers
set -eu
while [ "$1" != -H ]; do shift; done
[ "$2" = "ldap://127.0.0.1:${STUB_PORT}" ]
