#!/bin/sh
set -e
cp vendor/create_oauth.php database/migrations/
test -f database/migrations/create_users.php
test -f bootstrap/cache/packages.php
: >bootstrap/cache/config.php
test -f storage/framework/views/.gitignore
: >storage/logs/laravel.log
: >"$IMAGE/tmp/session"
: >"$IMAGE/var/log/apache2/error.log"
echo $$ >"$IMAGE/run/apache2/httpd.pid"
echo "Apache serves"
