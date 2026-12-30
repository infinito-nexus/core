#!/bin/sh
config="$STUB_IMAGE/etc/opencloud"
case "$1" in
  init)
    [ ! -e "$config/opencloud.yaml" ] || exit 1
    touch "$config/opencloud.yaml"
    ;;
  server)
    mkdir -p "$STUB_IMAGE/var/lib/opencloud/nats" || exit 1
    [ ! -e "$config/proxy.yaml" ] || cat "$config/proxy.yaml"
    ;;
esac
