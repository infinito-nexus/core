#!/usr/bin/env bash
# Param: STUB_LOG  file that receives one line per call: the content of the
#                  package it installs
set -eu
echo "$(<"${*: -1}")" >>"${STUB_LOG:?}"
