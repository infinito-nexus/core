#!/usr/bin/env bash
# Param: every argument is a test file that starts OpenLDAP servers in namespaces of its own.
set -euo pipefail

here="$(dirname "${BASH_SOURCE[0]}")"
profile=usr.sbin.slapd

bash "${here}/../../install/apt.sh" slapd ldap-utils
sudo systemctl disable --now slapd
if [[ -e "/etc/apparmor.d/${profile}" && ! -e "/etc/apparmor.d/disable/${profile}" ]]; then
	sudo ln -s "/etc/apparmor.d/${profile}" /etc/apparmor.d/disable/
	sudo apparmor_parser --remove "/etc/apparmor.d/${profile}"
fi
exec bash "${here}/privileged.sh" "$@"
