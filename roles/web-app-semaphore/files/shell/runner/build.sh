#!/usr/bin/env bash
# Args:
#   account <user> <uid> <gid> <repository> <tmp>  create the runner account, link the app-control repository, route ssh through the egress proxy, share the Ansible collections and create the work directory
#   roles                                          place the pinned custom roles in the checkout and make them readable for the runner account
#   release <dir>                                  record the core version and changelog the runner reports in <dir>, and in federation-digest-file the digest file a deploy of this core writes, left empty by a core without platform monitoring
#   sandbox <entrypoint>                           write the entrypoint that starts the runner inside the sandbox spawner
#   semaphore <tarball> <dir>                      unpack the Semaphore source into <dir> and apply every runner patch, failing on any that does not apply
# Env:
#   INFINITO_SRC_DIR   checkout of the base image
#   INFINITO_VENV_DIR  virtualenv of the base image
set -euo pipefail

readonly SRC="${INFINITO_SRC_DIR:?INFINITO_SRC_DIR must be set by the base image}"
ROLE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
readonly ROLE
readonly COLLECTIONS="/usr/share/ansible/collections"

account() {
  local user="$1" uid="$2" gid="$3" repository="$4" tmp="$5"
  groupadd --gid "${gid}" "${user}"
  useradd --uid "${uid}" --gid "${gid}" --create-home --shell /bin/bash "${user}"
  ln -s "${ROLE}/shell/repository" "${repository}"
  test -f "${repository}/app-control.sh"
  test -f "${repository}/deploy.sh"
  install -d -m 0755 /etc/ssh/ssh_config.d
  test -f "${ROLE}/python/egress_connect.py"
  printf 'Match exec "printenv EGRESS_PROXY >/dev/null"\n    ProxyCommand python3 %s/python/egress_connect.py %%h %%p\n' "${ROLE}" \
    >/etc/ssh/ssh_config.d/50-egress.conf
  test -d /root/.ansible/collections/ansible_collections
  install -d -m 0755 "${COLLECTIONS}"
  cp -a /root/.ansible/collections/. "${COLLECTIONS}/"
  chmod -R a+rX "${COLLECTIONS}"
  install -d -o "${uid}" -g "${gid}" -m 0700 "${tmp}"
}

roles() {
  "${INFINITO_VENV_DIR:?INFINITO_VENV_DIR must be set by the base image}/bin/infinito" administration roles pull
  "${INFINITO_VENV_DIR}/bin/infinito" administration roles list --paths |
    sed "s|^|${SRC}/|" | xargs -r -d '\n' chmod -R a+rX
  rm -rf "${SRC}/build/custom-roles"
}

release() {
  local dir="$1" share="${SRC}/utils/platform_monitoring.py"
  install -d -m 0755 "${dir}"
  awk -F '"' '/^\[/ { section = $0 } section == "[project]" && /^version[[:space:]]*=/ { print $2; exit }' \
    "${SRC}/pyproject.toml" >"${dir}/core-version"
  test -s "${dir}/core-version"
  install -m 0644 "${SRC}/CHANGELOG.md" "${dir}/CHANGELOG.md"
  : >"${dir}/federation-digest-file"
  if grep -qs '"digest-file"' "${share}"; then
    python3 -I "${share}" digest-file "${SRC}" >"${dir}/federation-digest-file"
    test -s "${dir}/federation-digest-file"
  fi
}

sandbox() {
  local entrypoint="$1"
  command -v setpriv
  test -f "${ROLE}/python/sandbox/spawner.py"
  test -f "${ROLE}/python/provision/sandbox.py"
  install -d -m 0755 "$(dirname "${entrypoint}")"
  printf '#!/bin/sh\nexec python3 -E -s %s/python/sandbox/spawner.py serve /usr/local/bin/semaphore runner start --no-config "$@"\n' "${ROLE}" \
    >"${entrypoint}"
  chmod 0755 "${entrypoint}"
}

semaphore_source() {
  local tarball="$1" dir="$2" patch
  local patches=("${ROLE}"/runner/patch/*.patch)
  test -f "${patches[0]}"
  install -d -m 0755 "${dir}"
  tar --strip-components=1 -xzf "${tarball}" -C "${dir}"
  for patch in "${patches[@]}"; do
    git -C "${dir}" apply --verbose "${patch}"
  done
}

case "${1:-}" in
account) account "${@:2}" ;;
roles) roles ;;
release) release "${@:2}" ;;
sandbox) sandbox "${@:2}" ;;
semaphore) semaphore_source "${@:2}" ;;
*)
  echo "usage: build.sh account <user> <uid> <gid> <repository> <tmp> | roles | release <dir> | sandbox <entrypoint> | semaphore <tarball> <dir>" >&2
  exit 2
  ;;
esac
