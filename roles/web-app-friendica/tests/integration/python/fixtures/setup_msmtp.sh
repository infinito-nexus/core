#!/bin/sh
set -eu
if [ -n "${SMTP_DOMAIN+x}" ] && [ -n "${SMTP+x}" ]; then
	echo "www-data: no-reply@${SMTP_DOMAIN}" >"${IMAGE}/etc/aliases"
	echo "host ${SMTP}" >"${IMAGE}/etc/msmtprc"
fi
echo "Friendica starts"
