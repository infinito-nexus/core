#!/bin/sh
# Env:
#   STUB_DIR  folder with the answers of `occ status` in the files 0, 1, ...;
#             each finished sleep moves on to the next one
set -eu
cat "${STUB_DIR:?}/$(wc -l <"$STUB_DIR/sleeps")"
