#!/usr/bin/env bash
# Param: STUB_LOG   file that receives one line per call, as stdout does
# Param: STUB_LMS   exit status of the call
set -eu
echo "lms $*" | tee -a "${STUB_LOG:?}"
exit "${STUB_LMS:?}"
