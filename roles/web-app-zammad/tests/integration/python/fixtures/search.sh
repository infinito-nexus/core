#!/bin/sh
set -eu
home="$IMAGE/usr/share/elasticsearch"
: >"$home/config/elasticsearch.keystore"
: >"$home/logs/gc.log"
: >"$IMAGE/tmp/elasticsearch"
cat "$home/config/jvm.options"
