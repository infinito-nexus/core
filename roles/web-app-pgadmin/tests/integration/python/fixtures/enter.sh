#!/bin/bash
# Env: IMAGE the root of the image; CONFIG_DISTRO_FILE_PATH; DEFAULT_CONFIG the path without it.
set -euo pipefail
exec cat "${IMAGE}${CONFIG_DISTRO_FILE_PATH:-${DEFAULT_CONFIG}}"
