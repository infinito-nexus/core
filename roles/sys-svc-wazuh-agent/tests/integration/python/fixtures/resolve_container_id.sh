#!/usr/bin/env bash
# Param 1: name of the stack
# Param 2: key of the service
echo "${1:?}_${2:?}.1"
