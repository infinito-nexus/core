#!/bin/sh
out=""; while [ "$#" -gt 0 ]; do [ "$1" = "-o" ] && out="$2"; shift; done; cp "$FAKE_IMAGE" "$out"
