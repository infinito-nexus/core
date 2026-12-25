#!/bin/sh
# Param: $STUB_READINGS  file with one replica reading per line, the next one first
head -n 1 "$STUB_READINGS"
exec sed -i 1d "$STUB_READINGS"
