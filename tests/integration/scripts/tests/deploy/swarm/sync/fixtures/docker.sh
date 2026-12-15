#!/usr/bin/env bash
printf "%s\n" "$*" >>"${STUB_LOG}"
case "$1" in
inspect)
  [ "${STUB_RUNNING}" != missing ] || exit 1
  echo "${STUB_RUNNING}"
  ;;
ps)
  case "$*" in *"label=infinito.worktree=own"*)
    for id in ${STUB_ACT_IDS}; do echo "${id}"; done ;;
  esac
  ;;
exec) exit "${STUB_EXEC_RC}" ;;
esac
