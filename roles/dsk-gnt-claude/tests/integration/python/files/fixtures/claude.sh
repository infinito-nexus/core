#!/usr/bin/env bash
printf '%s\n' "${ANTHROPIC_BASE_URL}" "${ANTHROPIC_AUTH_TOKEN}" "${ANTHROPIC_MODEL}" "$@" >"${STUB_LOG}"
