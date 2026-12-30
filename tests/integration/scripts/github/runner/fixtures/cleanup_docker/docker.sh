#!/usr/bin/env bash
#   STUB_LOG  file that receives one line per call
printf '%s\n' "$*" >>"${STUB_LOG:?}"
