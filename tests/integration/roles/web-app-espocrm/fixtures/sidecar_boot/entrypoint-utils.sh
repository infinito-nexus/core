#!/bin/bash
# Param: $SIDECAR_TAG - name the stub writes into the trace
# Param: $TRACE - file the stub appends its start and end lines to
# Param: $RELEASE - file whose existence lets the write finish
applyConfigEnv() {
	printf '%s start\n' "$SIDECAR_TAG" >>"$TRACE"
	while [ ! -e "$RELEASE" ]; do
		sleep 0.05
	done
	printf '%s end\n' "$SIDECAR_TAG" >>"$TRACE"
}
