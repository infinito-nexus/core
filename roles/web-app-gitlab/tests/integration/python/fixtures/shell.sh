#!/bin/sh
set -eu
: >"$IMAGE/etc/ssh/ssh_host_ed25519_key"
cat "$IMAGE/srv/gitlab-shell/VERSION"
