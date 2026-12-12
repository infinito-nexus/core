#!/usr/bin/env bash
for ((_fixture_round = 0; _fixture_round < $1; _fixture_round++)); do
	# shellcheck source=/dev/null
	source scripts/meta/env/load.sh
done
printf '%s\n' \
	"DOCKER_HOST=${DOCKER_HOST:-}" \
	"INFINITO_STACK_NAME=${INFINITO_STACK_NAME:-}" \
	"INFINITO_CONTAINER=${INFINITO_CONTAINER:-}"
