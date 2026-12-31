#!/bin/sh
[ "$1" != info ] || echo /docker
echo "$1 $2" >>"$CALLS"
