#!/usr/bin/env bash
printf '%s\n' "$*" >>"${DOCKER_LOG}"
case " $* " in *" up --detach --wait "*) exit 97 ;; esac
exit 0
