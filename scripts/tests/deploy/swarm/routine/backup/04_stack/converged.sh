#!/usr/bin/env bash
# Arguments:
#   $1 STACK_NAME  stack whose services must all reach their desired replicas
# Output:
#   "stack <name> converged" and exit 0 once every service shows N/N;
#   FAILURE on stderr and exit 1 after 90 polls of 2 s
set -euo pipefail

STACK_NAME="${1:?usage: 04_stack/converged.sh STACK_NAME}"

for _ in $(seq 1 90); do
	replicas="$(docker stack services "${STACK_NAME}" --format '{{.Replicas}}')"
	if [ -n "${replicas}" ] && ! printf '%s\n' "${replicas}" | grep -qvE '^([0-9]+)/\1$'; then
		echo "    stack ${STACK_NAME} converged"
		exit 0
	fi
	sleep 2
done
echo "FAILURE: stack ${STACK_NAME} did not converge after the update pass" >&2
exit 1
