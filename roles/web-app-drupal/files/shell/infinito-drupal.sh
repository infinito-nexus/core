#!/usr/bin/env bash
# Param: $1  install, pending, update or restore; the last line on stdout is installed, pending, updated, restored or current
# Param: $2  install: site name; others: directory that holds the dump while an update runs
# Param: $3  install: site mail address; update: seconds after which the update counts as failed
set -euo pipefail
shopt -s inherit_errexit

fail() {
	echo "infinito-drupal: $1" >&2
	exit 1
}

site_exists() {
	local tables
	tables="$(drush sql:query --extra=--skip-column-names \
		"SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()")" ||
		fail "the database does not answer"
	[ "$tables" != 0 ] || return 1
	[ "$(drush core:status --field=bootstrap)" = Successful ] ||
		fail "the database holds ${tables} tables, but Drupal does not start with it"
	[ "$(drush state:get install_task)" = "done" ] ||
		fail "the first installation did not end; empty the database and deploy again"
}

up_to_date() {
	local updates
	updates="$(drush updatedb:status --format=json)" || fail "Drupal does not tell which updates are open"
	[ -z "$updates" ] || [ "$updates" = "[]" ]
}

install() {
	local result=current
	if site_exists; then
		up_to_date || fail "the database still needs updates; deploy again, the next deploy runs them"
		drush cache:rebuild
	else
		drush site:install /opt/drupal/recipes/infinito --yes --quiet --site-name="$1" --site-mail="$2" \
			install_configure_form.enable_update_status_module=NULL \
			install_configure_form.enable_update_status_emails=NULL
		result=installed
	fi
	drush pm:install --yes infinito_sso openid_connect redis
	echo "$result"
}

pending() {
	local dump="$1/before-update.sql" blockers
	[ ! -e "$dump" ] || fail "${dump} is left from an update that did not end; bring it back with restore or delete it"
	if site_exists && ! up_to_date; then
		blockers="$(drush php:script /opt/drupal/blockers.php)"
		[ -z "$blockers" ] || fail "Drupal refuses to update this database: ${blockers}"
		echo pending
		return
	fi
	echo current
}

restore() {
	local dump="$1/before-update.sql"
	[ -s "$dump" ] || fail "there is no dump at ${dump}"
	drush sql:drop --yes
	drush sql:query --file="$dump"
	rm "$dump"
	echo restored
}

update() {
	local dump="$1/before-update.sql" state
	state="$(pending "$1")"
	if [ "$state" = current ]; then
		echo current
		return
	fi
	(umask 077 && drush sql:dump --result-file="${dump}.part")
	mv "${dump}.part" "$dump"
	if ! timeout "$2" drush updatedb --yes || ! (up_to_date); then
		restore "$1"
		fail "the update failed; the database is as it was before"
	fi
	rm "$dump"
	echo updated
}

case "${1:?install, pending, update or restore}" in
install) install "${2:?site name}" "${3:?site mail address}" ;;
pending) pending "${2:?directory of the dump}" ;;
restore) restore "${2:?directory of the dump}" ;;
update) update "${2:?directory of the dump}" "${3:?seconds}" ;;
*) fail "unknown command $1" ;;
esac
