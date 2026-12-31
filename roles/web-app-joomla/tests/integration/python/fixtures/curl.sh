#!/bin/sh
set -e
while [ "$1" != -o ]; do shift; done
cp "$PACKAGE" "$2"
