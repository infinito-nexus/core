#!/usr/bin/env bash
case "$*" in
"-m cli.administration.infra cache-name frontend") echo stub-package-cache-frontend ;;
"-m cli.administration.infra docker inspect stub-package-cache-frontend") [ -n "${STUB_FRONTEND}" ] ;;
*) exit 1 ;;
esac
