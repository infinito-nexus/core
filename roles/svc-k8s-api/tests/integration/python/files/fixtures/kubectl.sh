#!/bin/sh
printf "%s|" "$KUBECONFIG" "$@"
exit 7
