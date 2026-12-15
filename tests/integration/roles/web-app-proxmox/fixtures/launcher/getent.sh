#!/bin/sh
grep "^$2:" "$FAKE_ROOT/etc/shadow"
