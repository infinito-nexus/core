#!/bin/sh
printf "%s\n" "$*" >>"${STUB_DISPATCHER_LOG:?}"
