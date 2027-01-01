#!/bin/sh
# Param: LIVE_MODE the Spec.Mode docker reports for the running service
# Param: DEPLOY_RC the exit code of the stack deploy
# Param: DOCKER_LOG the file every call is appended to
printf '%s\n' "$*" >> "$DOCKER_LOG"
case "$1 $2" in
"service inspect") printf '%s\n' "$LIVE_MODE" ;;
"stack deploy") exit "$DEPLOY_RC" ;;
esac
exit 0
