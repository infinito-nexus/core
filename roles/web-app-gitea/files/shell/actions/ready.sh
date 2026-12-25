#!/bin/sh
# Param: DOCKER_CERT_PATH is where the engine puts the client keys while it can run jobs
set -eu

test -s "${DOCKER_CERT_PATH:?names no directory}/key.pem"
