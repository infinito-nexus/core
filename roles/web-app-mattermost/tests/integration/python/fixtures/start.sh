#!/bin/sh
set -eu
: >"$IMAGE/tmp/plugintmp"
printf 'root of %s\n' "$MM_SERVICESETTINGS_SITEURL" >"$IMAGE/mattermost/client/root.html"
: >"$IMAGE/mattermost/client/plugins/bundle.js"
: >"$IMAGE/var/tmp/mattermost_local.socket"
cat "$IMAGE/mattermost/client/main.js"
