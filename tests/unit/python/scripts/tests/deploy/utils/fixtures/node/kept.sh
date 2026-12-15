#!/usr/bin/env bash
# Param: $1         the deploy script whose cleanup trap runs
# Param: NODE_LOG   file every docker call and stack teardown is appended to
# Param: DOCKER_RC  exit status of every docker call
stubs="$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")/bin"
env -u BASH_ENV PATH="${stubs}:${PATH}" PYTHON="${stubs}/teardown-python" bash "$1"
