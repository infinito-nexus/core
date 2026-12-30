#!/bin/sh
case "$*" in
*service*ps*Node*) echo worker-1 ;;
*service*ps*) echo Running ;;
*filter*com.docker.swarm.service.name=gitea_gitea*) echo 0123456789ab ;;
esac
