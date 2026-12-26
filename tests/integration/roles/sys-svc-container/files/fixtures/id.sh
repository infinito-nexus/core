#!/bin/sh
case "$*" in
-u) echo 1000 ;;
"-u www-data") echo 33 ;;
*) exit 1 ;;
esac
