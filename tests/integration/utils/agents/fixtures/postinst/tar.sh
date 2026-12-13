#!/bin/sh
printf '%s\n' "$*" >>"${STUB_TAR_LOG:?}"
