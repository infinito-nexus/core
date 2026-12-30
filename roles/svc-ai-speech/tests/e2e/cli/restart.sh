#!/usr/bin/env bash
# shellcheck shell=bash
#
# Env (rendered into test.env from templates/test.env.j2):
#   SPEECH_NAMESPACE     namespace of the role
#   SPEECH_READY_TIMEOUT how long a restarted service may take, as kubectl reads it
#   SPEECH_SERVICES      services that fill a model volume, separated by commas

set -euo pipefail

IFS=, read -r -a services <<<"${SPEECH_SERVICES}"
for service in "${services[@]}"; do
	kubectl --namespace "${SPEECH_NAMESPACE}" rollout restart "deployment/${service}"
	kubectl --namespace "${SPEECH_NAMESPACE}" rollout status "deployment/${service}" \
		--timeout "${SPEECH_READY_TIMEOUT}"
	pod="$(kubectl --namespace "${SPEECH_NAMESPACE}" get pods \
		--selector "app.kubernetes.io/name=${service}" \
		--sort-by .metadata.creationTimestamp --output name | tail -n 1)"
	outcome="$(kubectl --namespace "${SPEECH_NAMESPACE}" logs "${pod}" --container seed-0)"
	case "${outcome}" in
	*'"fetched": [], "held": ["'*) echo "[OK] ${service} came back without a download" ;;
	*)
		echo "[FAIL] ${service} came back with: ${outcome}" >&2
		exit 1
		;;
	esac
done
