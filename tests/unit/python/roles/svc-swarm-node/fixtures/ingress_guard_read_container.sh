#!/bin/bash
case "$1 $2" in
  "info --format")
    format="$3"
    format="${format//'{{.Swarm.LocalNodeState}}'/$SWARM_STATE}"
    printf '%s\n' "${format//'{{.Swarm.ControlAvailable}}'/$SWARM_CONTROL}"
    ;;
  "service ls") echo svc1 ;;
  "service inspect") echo "port null" ;;
  "node ls") echo node1 ;;
  "node inspect") echo "node 10.0.0.2" ;;
esac
