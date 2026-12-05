#!/bin/sh
# Args:
#   $1  the web user that must own the LDAP log and the file cache
#   $2  path of the LDAP log
#   $3  path of the file cache the CLI and the web process share
# Returns:
#   prints "changed" when it handed the log or a cache entry to $1
changed=
if [ -e "$2" ] && [ "$(stat -c %U "$2")" != "$1" ]; then
	chown "$1" "$2" || exit 1
	changed=1
fi
if [ -d "$3" ]; then
	foreign=$(find "$3" ! -user "$1" -print -quit) || exit 1
	if [ -n "$foreign" ]; then
		find "$3" ! -user "$1" -exec chown "$1" {} + || exit 1
		changed=1
	fi
fi
[ -z "$changed" ] || echo changed
