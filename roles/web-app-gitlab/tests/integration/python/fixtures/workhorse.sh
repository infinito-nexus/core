#!/bin/sh
set -eu
mkdir "$IMAGE/tmp/gitlab"
: >"$IMAGE/var/log/gitlab/workhorse.log"
cat "$IMAGE/srv/gitlab/public/index.html"
