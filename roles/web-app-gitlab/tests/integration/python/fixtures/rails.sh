#!/bin/sh
set -eu
: >"$IMAGE/srv/gitlab/tmp/.gitlab_kas_secret"
: >"$IMAGE/var/log/gitlab/production_json.log"
: >"$IMAGE/tmp/bundler"
private=$(find "$IMAGE/tmp" -maxdepth 0 \( ! -perm -002 -o -perm -1000 \))
[ -n "$private" ] || {
	echo "could not find a temporary directory" >&2
	exit 1
}
cat "$IMAGE/srv/gitlab/config.ru"
