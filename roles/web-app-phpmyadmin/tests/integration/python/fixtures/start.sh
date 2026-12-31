#!/bin/bash
# Env: IMAGE the root of the image; PMA_USER_CONFIG_BASE64 of the env file.
set -euo pipefail
settings="${IMAGE}/etc/phpmyadmin"
echo "a secret of this start" >"${settings}/config.secret.inc.php"
echo "${PMA_USER_CONFIG_BASE64}" | base64 -d >"${settings}/config.user.inc.php"
echo 1 >"${IMAGE}/run/apache2/apache2.pid"
: >"${IMAGE}/tmp/php-upload"
: >"${IMAGE}/var/www/html/tmp/template-cache"
exec cat "${settings}/config.inc.php" "${settings}/config.user.inc.php"
