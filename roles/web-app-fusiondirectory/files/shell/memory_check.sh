#!/bin/bash
set -euo pipefail

main="${NGINX_WEBROOT%/}/html/main.php"
sed -i "s/^if (memory_get_usage() > (to_byte(/if (ini_get('memory_limit') !== '-1' \&\& memory_get_usage() > (to_byte(/" "${main}"
grep -qF "ini_get('memory_limit') !== '-1'" "${main}"
