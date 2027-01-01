#!/bin/sh
set -eu
install="$IMAGE/opt/atlassian/confluence"
classes="$install/confluence/WEB-INF/classes"
printf 'proxy %s\n' "$ATL_PROXY_NAME" >"$install/conf/server.xml"
printf 'home %s\n' "$CONFLUENCE_HOME" >"$classes/confluence-init.properties"
: >"$IMAGE/tmp/hsperfdata"
: >"$install/logs/catalina.out"
: >"$install/temp/upload"
: >"$install/work/session"
: >"$IMAGE$CONFLUENCE_HOME/confluence.cfg.xml"
cat "$install/conf/server.xml" "$install/conf/web.xml" "$classes/confluence-init.properties" "$classes/log4j.properties"
