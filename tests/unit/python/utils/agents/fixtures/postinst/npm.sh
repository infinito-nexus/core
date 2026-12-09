#!/bin/sh
printf '%s\n' "$*" >>"${STUB_NPM_LOG:?}"
