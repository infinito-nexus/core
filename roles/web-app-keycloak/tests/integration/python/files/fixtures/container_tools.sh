#!/bin/bash
PATH="$STUB_TOOLS"
export PATH
shift 2
exec sh -c "$@"
