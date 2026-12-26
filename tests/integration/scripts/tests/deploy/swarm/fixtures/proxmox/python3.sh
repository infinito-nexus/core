#!/usr/bin/env bash
case "$2" in
utils.tests.swarm.derive_includes) echo web-app-proxmox ;;
cli.administration.inventory.provision)
	mkdir -p "$3/host_vars"
	printf '%s' "$STUB_MANAGER_VARS" >"$3/host_vars/mgr.yml"
	;;
utils.tests.swarm.write.node_vars) exec "$REAL_PYTHON" "$@" ;;
esac
