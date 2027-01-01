#!/bin/sh
# Env: CALLS
echo "container $*" >>"$CALLS"
case "$*" in
*.Node*) echo localhost ;;
*.CurrentState*) echo Running ;;
*.Health.Status*) echo healthy ;;
"ps "*) echo a-running-container ;;
esac
