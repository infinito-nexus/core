#!/usr/bin/env bash
# Param FAKE_PYTHON: interpreter that runs the modules of a host with the programs beside this file
PATH="$(dirname "$0"):${PATH}" exec "${FAKE_PYTHON:?}" "$@"
