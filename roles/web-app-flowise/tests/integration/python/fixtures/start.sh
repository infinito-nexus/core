#!/bin/bash
# Param: IMAGE - the folder that stands for the root of the image
# Param: LOG_PATH - that of the env file
# Param: DEFAULT_LOGS - the folder the program uses without LOG_PATH
set -euo pipefail
logs="${IMAGE}${LOG_PATH:-${DEFAULT_LOGS}}"
mkdir -p "${logs}" "${IMAGE}/home/node/.flowise/storage"
echo "server is listening" >"${logs}/server.log"
mkdir "${IMAGE}/tmp/profile-of-the-browser"
exec cat "${logs}/server.log"
