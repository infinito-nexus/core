#!/bin/sh
printf "%s\n" "$SSL_CERT_FILE"
stat -c %a "$SSL_CERT_FILE"
