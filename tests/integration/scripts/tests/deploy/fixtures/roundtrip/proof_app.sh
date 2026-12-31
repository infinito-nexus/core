#!/usr/bin/env bash
# Env: STUB_PROOF_APP - the app the lab names for its proof; empty fails the question
if [ "$*" = "-m utils.tests.kubernetes.matrix --proof-app" ]; then
	echo "${STUB_PROOF_APP:?}"
else
	echo "ran $*"
fi
