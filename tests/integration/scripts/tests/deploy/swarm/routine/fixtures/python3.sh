#!/usr/bin/env bash
if [ "$*" = "-m cli.administration.infra attach" ] && [ "${STUB_FRONTEND}" = up ]; then
	echo infinito-infra
fi
exit 0
