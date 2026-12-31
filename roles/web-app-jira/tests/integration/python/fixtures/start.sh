#!/bin/sh
set -eu
install="$IMAGE/opt/atlassian/jira"
printf 'proxy %s\n' "$ATL_PROXY_NAME" >"$install/conf/server.xml"
: >"$IMAGE/tmp/hsperfdata"
: >"$install/logs/catalina.out"
: >"$install/temp/upload"
: >"$install/work/session"
: >"$IMAGE/var/atlassian/application-data/jira/dbconfig.xml"
cat "$install/conf/server.xml" "$install/conf/web.xml"
