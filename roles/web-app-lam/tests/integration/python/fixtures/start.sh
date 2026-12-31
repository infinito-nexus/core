#!/bin/bash
# Env: IMAGE the folder that stands for the root of the image.
set -euo pipefail
php_ini="${IMAGE}/etc/php/8.4/apache2/php.ini"
config="${IMAGE}/var/lib/ldap-account-manager/config"
web_server="${IMAGE}/usr/sbin/apache2"
sed -i "s|^memory_limit =.*|memory_limit = 256M|" "${php_ini}"
cp "${config}/unix.sample.conf" "${config}/lam.conf"
echo 1 >"${IMAGE}/run/apache2/apache2.pid"
: >"${IMAGE}/tmp/php-upload"
if [[ -e "${web_server}.capability" ]]; then
	echo "${web_server}: Operation not permitted" >&2
	exit 126
fi
exec "${web_server}" "${php_ini}" "${config}/lam.conf"
