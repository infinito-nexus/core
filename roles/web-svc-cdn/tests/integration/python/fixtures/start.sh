#!/bin/sh
set -eu
export HOME="${IMAGE}/home/node" TMPDIR="${IMAGE}/tmp" ROLES_DIR="${IMAGE}/pkgsrc"
export CDN_WEB_ROOT="${IMAGE}/tmp/mirror"
sh "${IMAGE}/build_assets.sh"
cat "${CDN_WEB_ROOT}/npm/demo@1.0.0/dist/app.css"
