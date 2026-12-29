#!/usr/bin/env bash
case "$1 $2" in
"stack services") [ ! -e "${FAKE_STUCK}" ] || echo "demo_web 0/1" ;;
"service inspect")
	case "$*" in
	*'{{json .Spec.Mode}}'*) echo '{"Replicated":{}}' ;;
	*) echo "demo_web none -" ;;
	esac
	;;
esac
