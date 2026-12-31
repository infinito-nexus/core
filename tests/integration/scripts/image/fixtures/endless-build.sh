#!/usr/bin/env bash
printf '%s' "$$" >"${STUB_LOG}.new"
mv "${STUB_LOG}.new" "${STUB_LOG}"
exec sleep 300
