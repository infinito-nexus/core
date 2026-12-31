#!/bin/sh
# Env: DOCKER_LOG
echo "$*" >>"$DOCKER_LOG"
