#!/usr/bin/env bash

[ -f "$GITEA_CUSTOM/conf/app.ini" ] || echo "settings" >"$GITEA_CUSTOM/conf/app.ini"
chown 0:0 "$IMAGE/app/gitea/gitea"
