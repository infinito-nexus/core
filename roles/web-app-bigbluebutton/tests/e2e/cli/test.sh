#!/usr/bin/env bash
# Param: $BBB_TEST_AKKA_CONTAINER - container of apps-akka
# Param: $BBB_TEST_BUS_CONTAINER - container of redis, the message bus
# Param: $BBB_TEST_IS_STACK_HOST - true on the node that runs the compose project
set -euo pipefail

: "${BBB_TEST_AKKA_CONTAINER:?}"
: "${BBB_TEST_BUS_CONTAINER:?}"
: "${BBB_TEST_IS_STACK_HOST:?}"

if [[ "${BBB_TEST_IS_STACK_HOST}" != "true" ]]; then
    echo "SKIP: not the stack host; web-app-bigbluebutton only runs there"
    exit 0
fi

akka_started="$(container inspect --type container --format '{{.State.StartedAt}}' "${BBB_TEST_AKKA_CONTAINER}")"
bus_started="$(container inspect --type container --format '{{.State.StartedAt}}' "${BBB_TEST_BUS_CONTAINER}")"
akka_started_ns="$(date -d "${akka_started}" +%s%N)"
bus_started_ns="$(date -d "${bus_started}" +%s%N)"

if (( bus_started_ns > akka_started_ns )); then
    echo "FAIL: ${BBB_TEST_BUS_CONTAINER} (${bus_started}) started after ${BBB_TEST_AKKA_CONTAINER} (${akka_started})"
    echo "      A bus that restarts while apps-akka boots leaves it without a subscriber, and every join fails."
    exit 1
fi

echo "OK: ${BBB_TEST_BUS_CONTAINER} (${bus_started}) was up before ${BBB_TEST_AKKA_CONTAINER} (${akka_started})"
