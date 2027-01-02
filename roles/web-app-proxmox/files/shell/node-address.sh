#!/bin/sh
# Param PROXMOX_NODE_ADDRESS: address the VM bridge keeps for the node.
# Param PROXMOX_NODE_ADDRESS_UNIT: text of the systemd unit that sets and removes the bridge rules.
# Output: one "[CHANGED] ..." line when the unit or its rules were set anew.
set -eu

: "${PROXMOX_NODE_ADDRESS:?}" "${PROXMOX_NODE_ADDRESS_UNIT:?}"

SERVICE=infinito-node-address.service
UNIT="/etc/systemd/system/$SERVICE"
wanted="$(printf '%s' "$PROXMOX_NODE_ADDRESS_UNIT")"

loaded() {
	rules="$(ebtables -t nat -L PREROUTING)" || return 1
	printf '%s\n' "$rules" | grep -qE -- "--arp-ip-src $PROXMOX_NODE_ADDRESS( |\$)" || return 1
	printf '%s\n' "$rules" | grep -qE -- "--ip-src $PROXMOX_NODE_ADDRESS( |\$)"
}

current() {
	[ -f "$UNIT" ] || return 1
	[ "$(cat "$UNIT")" = "$wanted" ] || return 1
	systemctl -q is-enabled "$SERVICE" || return 1
	systemctl -q is-active "$SERVICE" || return 1
	loaded
}

current || {
	[ ! -f "$UNIT" ] || systemctl stop "$SERVICE"
	printf '%s\n' "$wanted" >"$UNIT"
	systemctl daemon-reload
	systemctl enable --now "$SERVICE"
	current || {
		echo "[FAIL] the VM bridge does not keep $PROXMOX_NODE_ADDRESS for the node" >&2
		exit 1
	}
	echo "[CHANGED] the VM bridge keeps $PROXMOX_NODE_ADDRESS for the node"
}
