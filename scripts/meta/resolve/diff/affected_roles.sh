#!/usr/bin/env bash
#
# Output (single line on stdout):
#   __ALL__                          full deploy needed. Emitted when:
#                                      * the diff is empty, OR
#                                      * any changed path outside
#                                        roles/<role>/ is neither a
#                                        Markdown or reStructuredText file
#                                        (the `.md`/`.rst` skip-list mirrors
#                                        scripts/meta/resolve/pr/scope.sh's
#                                        `is_markdown_or_rst`) nor under
#                                        tests/ or meta/official_roles.yml, OR
#                                      * meta/official_roles.yml drops an
#                                        entry or cannot be read (the
#                                        cli.meta.roles.applications.resolution.official
#                                        module exits non-zero), OR
#                                      * the diff contains only such
#                                        skipped paths and no role seeds
#                                        could be derived (a path under
#                                        tests/ seeds the role of its first
#                                        roles/<role>/ segment when
#                                        roles/<role> exists; a changed
#                                        meta/official_roles.yml seeds the
#                                        roles whose entry it adds or
#                                        changes), OR
#                                      * a seed is no directory under roles/
#                                        (resolver exit 1; an official seed
#                                        is one until `make roles-pull`
#                                        placed it), OR
#                                      * any seed role is non-modellable
#                                        in the reverse resolver
#                                        (resolver exit 2), OR
#                                      * the resolver itself errors out
#                                        (any other non-zero exit).
#   <token> [<token> ...]            restricted deploy set (whitelist).
#                                    A token is a role id, narrowed to the
#                                    variants that reach a seed where not all
#                                    of them do (`web-app-x#0,2`, see
#                                    utils.github.variant.selection).
#
# Pre-conditions:
#   - The host Python interpreter referenced by ${PYTHON:-python3} has the
#     project's resolver deps installed (e.g. via `make install`).
#   - `git fetch origin main` is reachable (caller already did checkout).
#   - The official roles meta/official_roles.yml bundles are placed under
#     roles/ (`make roles-pull`), so an official seed and the roles that
#     consume one enter the closure.
#
# Exit codes:
#   0 in all defined output cases (including the fail-safe __ALL__).
#   The script is fail-safe by design: any resolver failure widens the
#   deploy matrix to "all", it never narrows it.

set -euo pipefail

PYTHON="${PYTHON:-python3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
cd "$REPO_ROOT"

if [[ -f "scripts/meta/env/load.sh" ]]; then
	# shellcheck source=scripts/meta/env/load.sh
	source "scripts/meta/env/load.sh"
fi

emit_all() {
	echo "__ALL__"
	exit 0
}

baseline_remote="$(./scripts/meta/resolve/baseline_remote.sh)"
git fetch --quiet --no-tags --depth=50 "${baseline_remote}" main:refs/remotes/origin/main --force >/dev/null 2>&1 ||
	git fetch --quiet --no-tags "${baseline_remote}" main:refs/remotes/origin/main --force

base="$(git merge-base origin/main HEAD 2>/dev/null)" || base="origin/main"
mapfile -t changed_paths < <(git diff --name-only "${base}" HEAD --)

if ((${#changed_paths[@]} == 0)); then
	emit_all
fi

declare -A seed_roles=()
official_manifest="meta/official_roles.yml"
official_changed=0

for path in "${changed_paths[@]}"; do
	[[ -z "${path}" ]] && continue
	if [[ "${path}" == "${official_manifest}" ]]; then
		official_changed=1
		continue
	fi
	if [[ "${path}" == tests/* ]]; then
		rest="${path#*/roles/}"
		role="${rest%%/*}"
		if [[ "${rest}" != "${path}" && "${rest}" == */* && -n "${role}" && -d "roles/${role}" ]]; then
			seed_roles["${role}"]=1
		fi
		continue
	fi
	if [[ "${path}" != roles/*/* ]]; then
		case "${path}" in
		*.md | *.rst)
			continue
			;;
		esac
		emit_all
	fi
	role="${path#roles/}"
	role="${role%%/*}"
	[[ -z "${role}" ]] && emit_all
	seed_roles["${role}"]=1
done

if ((official_changed)); then
	official_roles="$(
		"${PYTHON}" -m cli.meta.roles.applications.resolution.official --base "${base}" --head HEAD
	)" || emit_all
	for role in ${official_roles}; do
		seed_roles["${role}"]=1
	done
fi

if ((${#seed_roles[@]} == 0)); then
	emit_all
fi

mapfile -t seed_list < <(printf '%s\n' "${!seed_roles[@]}" | sort)

set +e
resolved="$(
	"${PYTHON}" -m cli.meta.roles.applications.resolution.affected \
		--changed-roles "${seed_list[@]}"
)"
resolver_rc=$?
set -e

if ((resolver_rc != 0)); then
	emit_all
fi

resolved="${resolved//$'\r'/}"
resolved="${resolved#"${resolved%%[![:space:]]*}"}"
resolved="${resolved%"${resolved##*[![:space:]]}"}"

if [[ -z "${resolved}" ]]; then
	emit_all
fi

printf '%s\n' "${resolved}"
