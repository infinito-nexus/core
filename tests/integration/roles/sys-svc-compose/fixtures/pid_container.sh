#!/bin/sh
[ "$*" = "inspect --type container --format {{.State.Pid}} app" ] && echo 4711
