#!/usr/bin/env bash
exec "${STUB_PYTHON}" -m utils.agents.pre_push --role "${STUB_ROLE}" -- "$@"
