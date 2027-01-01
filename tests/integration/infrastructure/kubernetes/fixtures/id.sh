#!/bin/sh
case "$*" in
-u | "-u $POD_USER_NAME") echo "$POD_USER" ;;
"-u root") echo 0 ;;
*) exit 1 ;;
esac
