#!/usr/bin/env bash
echo "$$" >"$1"
sleep 300 &
echo "$!" >"$2"
wait
