#!/bin/sh
# Param: $STUB_ENVIRONMENT     value of the unit property Environment
# Param: $STUB_EXEC_START_PRE  value of the unit property ExecStartPre
case "$4" in
Environment) echo "$STUB_ENVIRONMENT" ;;
ExecStartPre) echo "$STUB_EXEC_START_PRE" ;;
esac
