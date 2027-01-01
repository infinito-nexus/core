#!/bin/bash
# Env: IMAGE the folder that stands for the root of the image.
set -euo pipefail
code="${IMAGE}/usr/src/yourls"
cd "${IMAGE}/var/www/html"
tar --create --directory "${code}" . | tar --extract --no-overwrite-dir
cp "${code}/user/config-container.php" user/config.php
echo 1 >"${IMAGE}/run/apache2/apache2.pid"
exec cat yourls-loader.php user/config.php user/cache.php
