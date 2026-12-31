#!/usr/bin/env bash
# Param FAKE_DPKG: file every call is recorded in
if [ "$*" != "--purge wazuh-agent" ]; then
	echo "dpkg knows no $*" >&2
	exit 2
fi
echo "$*" >>"${FAKE_DPKG:?}"
echo "Purging configuration files for wazuh-agent"
