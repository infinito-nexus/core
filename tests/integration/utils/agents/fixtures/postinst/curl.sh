#!/bin/sh
while [ "$#" -gt 1 ]; do
    if [ "$1" = "-o" ]; then
        cp "${STUB_PAYLOAD:?}" "$2"
    fi
    shift
done
