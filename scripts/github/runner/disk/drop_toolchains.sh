#!/usr/bin/env bash
# Usage: disk/drop_toolchains.sh ROOT
# Param: $1 filesystem root the toolchains lie under, / on a runner
set -euo pipefail

ROOT="${1:?usage: disk/drop_toolchains.sh ROOT}"
ROOT="${ROOT%/}"

if [ -n "${ACT:-}" ]; then
	echo "::error::disk/drop_toolchains.sh refuses to run under act: it would delete toolchains of the operator's own machine" >&2
	exit 1
fi
if [ "${RUNNER_ENVIRONMENT:-}" != github-hosted ]; then
	echo "::notice::disk/drop_toolchains.sh removed nothing: not a GitHub-hosted runner (RUNNER_ENVIRONMENT='${RUNNER_ENVIRONMENT:-}')"
	exit 0
fi

shopt -s nullglob
toolchains=(
	"${ROOT}"/etc/skel/.{cargo,nvm,rustup}
	"${ROOT}"/home/*/.{cargo,nvm,rustup}
	"${ROOT}"/home/linuxbrew
	"${ROOT}"/opt/microsoft
	"${ROOT}"/usr/local/aws-cli
	"${ROOT}"/usr/local/julia*
	"${ROOT}"/usr/local/share/{chromedriver-*,chromium,edge_driver,powershell,vcpkg}
	"${ROOT}"/usr/share/{apache-maven-*,az_*,gradle-*,miniconda,sbt,swift}
)

df -h "${ROOT}/"
for toolchain in "${toolchains[@]}"; do
	[ -e "${toolchain}" ] || continue
	sudo du -sh "${toolchain}"
	sudo rm -rf -- "${toolchain}"
done
df -h "${ROOT}/"
