#!/usr/bin/env bash
printf '%s\n' "$@" >"${FAKE_JOURNAL_ARGS}"
printf '%s' "${FAKE_JOURNAL}"
exit "${FAKE_JOURNAL_RC}"
