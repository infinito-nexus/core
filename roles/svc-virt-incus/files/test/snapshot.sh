#!/bin/sh
# shellcheck shell=sh
#
# Args:
#   $1  mode: own (create and list a snapshot), refused (calls the certificate
#       must not make, its own snapshot's delete, rename and edit included)
#       or restore (ask the host helper to restore the snapshot)
#   $2  API address host:port
#   $3  project of the instance
#   $4  name of the instance
#   $5  directory holding client.crt and client.key
#   $6  name of the snapshot
#   $7  project of another instance
#   $8  name of another instance
#   $9  name prefix of a restore request snapshot
#   $10 storage pool of the instance

set -u

mode="$1"
api="https://$2"
project="$3"
instance="$4"
dir="$5"
snapshot="$6"
other_project="$7"
other="$8"
request="$9${snapshot}"
pool="${10}"

call() {
	if [ -n "${3:-}" ]; then
		curl -sk --connect-timeout 5 --max-time 30 -o /dev/null -w '%{http_code}' --cert "${dir}/client.crt" --key "${dir}/client.key" \
			-X "$1" -H 'Content-Type: application/json' -d "$3" "${api}$2"
	else
		curl -sk --connect-timeout 5 --max-time 30 -o /dev/null -w '%{http_code}' --cert "${dir}/client.crt" --key "${dir}/client.key" \
			-X "$1" "${api}$2"
	fi
}

own="/1.0/instances/${instance}"
case "${mode}" in
own)
	echo "create $(call POST "${own}/snapshots?project=${project}" "{\"name\": \"${snapshot}\"}")"
	tries=0
	until [ "$(call GET "${own}/snapshots/${snapshot}?project=${project}")" = "200" ] || [ "${tries}" -ge 60 ]; do
		tries=$((tries + 1))
		sleep 1
	done
	echo "list $(call GET "${own}/snapshots?project=${project}")"
	echo "present $(call GET "${own}/snapshots/${snapshot}?project=${project}")"
	;;
refused)
	echo "other $(call GET "/1.0/instances/${other}/snapshots?project=${other_project}")"
	echo "other_snapshot $(call POST "/1.0/instances/${other}/snapshots?project=${other_project}" "{\"name\": \"${snapshot}\"}")"
	echo "config $(call PATCH "${own}?project=${project}" '{"config": {"user.cli": "refused"}}')"
	echo "put_config $(call PUT "${own}?project=${project}" '{"config": {"security.privileged": "true"}, "devices": {}, "profiles": []}')"
	echo "restore_put $(call PUT "${own}?project=${project}" "{\"restore\": \"${snapshot}\"}")"
	echo "files_get $(call GET "${own}/files?project=${project}&path=/etc/hostname")"
	echo "files_post $(call POST "${own}/files?project=${project}&path=/root/cli-file-probe" 'refused')"
	echo "console $(call POST "${own}/console?project=${project}" '{"type": "console", "width": 80, "height": 24}')"
	echo "exec $(call POST "${own}/exec?project=${project}" '{"command": ["true"], "wait-for-websocket": false, "interactive": false}')"
	echo "state $(call PUT "${own}/state?project=${project}" '{"action": "stop", "force": true}')"
	echo "backup $(call POST "${own}/backups?project=${project}" '{"name": "cli-backup-probe"}')"
	echo "create $(call POST "/1.0/instances?project=${project}" '{"name": "cli-create-probe", "type": "container", "source": {"type": "none"}}')"
	echo "volume $(call POST "/1.0/storage-pools/${pool}/volumes/custom?project=${project}" '{"name": "cli-volume-probe", "config": {"size": "1MiB"}}')"
	echo "delete $(call DELETE "${own}?project=${project}")"
	echo "snapshot_delete $(call DELETE "${own}/snapshots/${snapshot}?project=${project}")"
	echo "snapshot_rename $(call POST "${own}/snapshots/${snapshot}?project=${project}" '{"name": "cli-renamed-probe"}')"
	echo "snapshot_edit $(call PATCH "${own}/snapshots/${snapshot}?project=${project}" '{"expires_at": "2000-01-01T00:00:00Z"}')"
	;;
restore)
	echo "request $(call POST "${own}/snapshots?project=${project}" "{\"name\": \"${request}\"}")"
	;;
*)
	echo "unknown mode ${mode}" >&2
	exit 2
	;;
esac
