#!/bin/sh
kind=${2##*ssh_host_}; kind=${kind%_key.pub}; printf '256 SHA256:%s root@pve (%s)\n' "$(sha256sum <"$2" | cut -c1-43)" "$(printf %s "$kind" | tr "[:lower:]" "[:upper:]")"
