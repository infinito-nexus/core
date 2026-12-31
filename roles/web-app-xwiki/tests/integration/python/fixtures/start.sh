#!/bin/sh
set -eu
web="$IMAGE/usr/local/tomcat/webapps/ROOT/WEB-INF"
data="$IMAGE/usr/local/xwiki/data"
: >"$IMAGE/tmp/cacerts"
mkdir -p "$data/tmp"
cp "$web/hibernate.cfg.xml" "$data/tmp/hibernate.cfg.xml"
sed "s/replacedatabase/$DB_DATABASE/" "$data/tmp/hibernate.cfg.xml" >"$web/hibernate.cfg.xml"
sed -i "s/^# xwiki.superadmin=/xwiki.superadmin=/" "$web/xwiki.cfg"
mkdir "$IMAGE/usr/local/tomcat/work/Catalina"
: >"$IMAGE/usr/local/tomcat/logs/catalina.log"
cat "$web/hibernate.cfg.xml" "$web/xwiki.cfg" "$web/web.xml"
