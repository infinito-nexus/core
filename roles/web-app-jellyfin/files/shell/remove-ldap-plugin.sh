#!/bin/bash
# Param: JELLYFIN_CT            id of the Jellyfin container on this node
# Param: JELLYFIN_REMOVAL_STEP  unload: empty the plugin folders, print "restart" while one exists
#                               finish: delete the folders and settings, once the server runs without the plugin
set -euo pipefail

case "${JELLYFIN_REMOVAL_STEP}" in
  unload)
    # shellcheck disable=SC2016
    container exec "${JELLYFIN_CT}" sh -ec '
      rm -rf "/config/plugins/LDAP Authentication_"*/* /config/plugins/configurations/LDAP-Auth.xml
      set -- "/config/plugins/LDAP Authentication_"*
      [ ! -e "$1" ] || echo restart'
    ;;
  finish)
    container exec "${JELLYFIN_CT}" sh -ec '
      rm -rf "/config/plugins/LDAP Authentication_"* /config/plugins/configurations/LDAP-Auth.xml'
    ;;
  *)
    echo "unknown JELLYFIN_REMOVAL_STEP '${JELLYFIN_REMOVAL_STEP}' (expected unload|finish)" >&2
    exit 1
    ;;
esac
