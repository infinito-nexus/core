#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-akaunting/tests/integration/python/test_pod.py
# Exception: the image's own start script ends with chmod and chown on the webroot, which a pod may not run on the root of its volume.
set -euo pipefail

a2enmod rewrite
mkdir -p storage/framework/{sessions,views,cache} storage/app/uploads
unset COMPANY_NAME COMPANY_EMAIL ADMIN_EMAIL ADMIN_PASSWORD
exec docker-php-entrypoint apache2-foreground
