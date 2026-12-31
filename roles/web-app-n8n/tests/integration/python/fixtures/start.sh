#!/bin/bash
# Env: IMAGE the folder that stands for the root of the image.
set -euo pipefail
page="${IMAGE}/home/node/.cache/n8n/public"
mkdir -p "${page}" "${IMAGE}/tmp/n8nDataTableUploads"
: >"${IMAGE}/home/node/.n8n/config"
cp "${IMAGE}/usr/local/lib/n8n-ui/index.html" "${page}/index.html"
exec cat "${page}/index.html"
