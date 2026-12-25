#!/bin/sh
# Param: STUB_ANSWERS (env) - folder with one answer file per name, in the form of busybox.
printf 'Server:\t\t127.0.0.11\nAddress:\t127.0.0.11:53\n\n'
cat "${STUB_ANSWERS:?}/$1"
