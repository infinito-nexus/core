#!/usr/bin/env bash
# Param: GARBAGE_COLLECTOR_MANIFEST_DIR (env) - manifest folder of the dispatcher.
# Param: MARKER_DIR (env) - folder that receives `locked` when a file of the manifest folder is locked.
shopt -s dotglob
for file in "${GARBAGE_COLLECTOR_MANIFEST_DIR:?}"/*; do
	[ -f "${file}" ] || continue
	flock --nonblock "${file}" true || touch "${MARKER_DIR:?}/locked"
done
