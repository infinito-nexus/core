#!/bin/sh
set -eu
if grep -q 'SNIPE_IT_PROFILE_COLUMNS'; then
	cat "$STUB_ROOT/at_risk"
else
	exit "$(cat "$STUB_ROOT/installed")"
fi
