#!/bin/sh
echo "$NODE $*" >>"$CALLS"
runs_here() { [ "$NODE" = "$DATABASE_NODE" ]; }
case "$*" in
"volume ls "*) [ "$NODE" != "$HOLDER" ] || echo jira_data ;;
"service inspect "*) echo paused ;;
"service ps $DATABASE "*) echo "$DATABASE_NODE" ;;
"ps "*"service.name=$DATABASE "*) ! runs_here || echo "$DATABASE_CONTAINER" ;;
"inspect "*" $DATABASE_CONTAINER") runs_here && echo true ;;
"exec "*" $DATABASE_CONTAINER psql "*)
	runs_here && [ "$PGPASSWORD" = fixture-password ] && grep -q jira.version.patched
	;;
"run "*) echo "the data fits the image" ;;
*) exit 1 ;;
esac
