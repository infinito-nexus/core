#!/bin/sh
# Env: API_OPEN_AT METRICS_OPEN_AT NAMES_MUTE_AT - the looks, counted from 1, or "always"
if [ "$5" = 53 ]; then
	echo "$4" >>looks
fi
look=$(wc -l <looks)
listed() {
	case " $1 " in *" $look "* | " always ") return 0 ;; esac
	return 1
}
if [ "$5" = 53 ]; then
	! listed "$NAMES_MUTE_AT"
elif [ "$5" = 9153 ]; then
	listed "$METRICS_OPEN_AT"
else
	[ "$4:$5" = "$KUBERNETES_SERVICE_HOST:$KUBERNETES_SERVICE_PORT" ] && listed "$API_OPEN_AT"
fi
