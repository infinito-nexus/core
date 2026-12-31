#!/usr/bin/env bash
set -euo pipefail
exec bash -c "$(sed -E "s#/(etc/pihole|var/log/pihole|usr/bin/bash_functions|opt/pihole)#${IMAGE}/\1#g" "$1")"
