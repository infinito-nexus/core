#!/bin/sh
printf '%s\n' "$*" >>"$BAO_FAKE_CALLS"
cat "$BAO_FAKE_REPLY"
exit "${BAO_FAKE_RC:-0}"
