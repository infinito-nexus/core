#!/bin/sh
set -eu
mkdir -p "$IMAGE/var/lib/odoo/sessions" "$IMAGE/var/lib/odoo/filestore"
: >"$IMAGE/tmp/report.pdf"
cat "$IMAGE/etc/odoo/odoo.conf"
