#!/bin/sh
set -e
test -f bootstrap/cache/packages.php
: >storage/framework/views/compiled.php
: >"$IMAGE/tmp/image"
echo "Horizon runs"
