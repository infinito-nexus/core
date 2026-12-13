#!/usr/bin/env bash
printf "%s\n" "$1" >>"${STUB_REPORT_LOG}"
exit "${STUB_REPORT_RC}"
