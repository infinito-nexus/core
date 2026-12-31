#!/usr/bin/env bash
# nocheck: mirrored-unit-test - a real shell runs it in roles/web-app-pihole/tests/integration/python/test_start_rights.py
# Param: PIHOLE_POD_UPSTREAMS    - JSON list of the DNS servers a new configuration starts with
# Param: PIHOLE_POD_GRAVITY_DAYS - age in days at which the block lists are loaded again
: "${PIHOLE_POD_UPSTREAMS:?}" "${PIHOLE_POD_GRAVITY_DAYS:?}"

DAY=86400
home=/etc/pihole
logs=/var/log/pihole

if [ ! -f "${home}/pihole.toml" ]; then
	printf '[dns]\nupstreams = %s\n' "${PIHOLE_POD_UPSTREAMS}" >"${home}/pihole.toml"
fi

# shellcheck source=/dev/null
source /usr/bin/bash_functions.sh
migrate_gravity
sh /opt/pihole/pihole-FTL-poststop.sh

upkeep() {
	local loaded
	while :; do
		find "${logs}" -name '*.log' -exec truncate -s 0 {} +
		loaded=$(pihole-FTL sqlite3 "${home}/gravity.db" "SELECT value FROM info WHERE property = 'updated'")
		if [ "$(($(date +%s) - loaded))" -ge "$((PIHOLE_POD_GRAVITY_DAYS * DAY))" ]; then
			pihole updateGravity
		fi
		sleep "${DAY}"
	done
}
upkeep &

exec pihole-FTL no-daemon
