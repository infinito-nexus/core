#!/bin/sh
# Env: KUBECTL_ANSWERS POD_SERVICE
cat >/dev/null
echo "$POD_SERVICE" >>"$KUBECTL_ANSWERS/entered"
