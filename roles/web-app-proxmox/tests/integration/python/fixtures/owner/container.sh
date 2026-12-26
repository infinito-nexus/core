#!/bin/sh
# Env: VOLUMES - directory that holds one directory per volume
# Env: RUNNING_USER - user of the running launcher, empty when none exists
# Env: CALLS - file that receives every call but the look at the launcher
# Env: ENGINE_DOWN - first word of the calls the engine does not answer
for name; do :; done
if [ "$1" = "$ENGINE_DOWN" ]; then
	echo "Cannot connect to the Docker daemon" >&2
	exit 1
fi
if [ "$1" = inspect ]; then
	if [ -z "$RUNNING_USER" ]; then
		echo "Error response from daemon: No such container: $name" >&2
		exit 1
	fi
	echo "$RUNNING_USER"
	exit 0
fi
echo "$1 $name" >>"$CALLS"
if [ "$1" != volume ]; then
	exit 0
fi
if [ ! -d "$VOLUMES/$name" ]; then
	echo "Error response from daemon: get $name: no such volume" >&2
	exit 1
fi
echo "$VOLUMES/$name"
