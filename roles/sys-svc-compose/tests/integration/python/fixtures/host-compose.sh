#!/bin/sh
printf '%s\n' "$*" >> "$STAGE_LOG_DIR/stage-${0##*/compose-}.log"
