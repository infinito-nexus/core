#!/bin/sh
# Env: SERVER_RUNS - seconds until it ends
# Env: SERVER_ENDS - status it ends with
sleep "$SERVER_RUNS"
exit "$SERVER_ENDS"
