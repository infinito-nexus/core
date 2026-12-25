#!/bin/sh
# Param: STUB_NODE_STATUS (env) - exit status of the getaddrinfo lookup.
exit "${STUB_NODE_STATUS:?}"
