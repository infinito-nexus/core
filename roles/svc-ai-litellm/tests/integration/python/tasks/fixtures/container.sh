#!/bin/sh
# Param: STUB_ROOT - the directory whose file calls gets one line for each call.
echo "$1 $2" >>"${STUB_ROOT}/calls"
