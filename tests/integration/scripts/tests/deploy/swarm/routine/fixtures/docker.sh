#!/usr/bin/env bash
case "$1 $2" in
"network ls") cat "${STUB_DIR}/nets" ;;
"service ls") cut -d' ' -f1 "${STUB_DIR}/services" ;;
"service inspect") cut -d' ' -f2- "${STUB_DIR}/services" ;;
"stack rm") exit 0 ;;
"stack services") cat "${STUB_DIR}/stack_services" ;;
*) exit 2 ;;
esac
