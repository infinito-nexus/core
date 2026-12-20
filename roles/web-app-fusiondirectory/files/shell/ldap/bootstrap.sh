#!/usr/bin/env bash
#
# Output: one line per schema, entry or ACL grant it added and per ACL entry it
#   stripped of members that no longer exist; nothing when all exist.
#
# Required env, supplied via `container exec -e KEY`:
#   FD_ADMIN_DN                DN of the platform administrator persona's entry
#   FD_ADMINISTRATOR_GROUP_DN  RBAC group granted the admin ACL role
#   FD_DIRECTORY_EDITOR_GROUP_DNS  ';'-separated role groups with write on every entry; the user-manager never targets their members
#   FD_USER_MANAGER_GROUP_DN   RBAC group granted the user-manager ACL role
#   FD_SELF_SERVICE_GROUP_DN   RBAC group granted the self-service ACL role
#   FD_GROUP_RDN               RDN of the groups branch (e.g. ou=groups)
#   FD_HTTP_HEADER_NAME        $_SERVER key suffix of the identity header (e.g. X_FORWARDED_PREFERRED_USERNAME)
#   FD_LOGIN_ATTRIBUTE         attribute a login name is matched against (e.g. uid)
#   FD_LOGIN_METHOD            FusionDirectory login method (LoginPost or LoginHTTPHeader)
#   FD_OGROUP_RDN              RDN of the object groups branch (e.g. ou=groups)
#   FD_THEME                   theme FusionDirectory renders in (e.g. breezy)
#   FD_TIMEZONE                timezone FusionDirectory renders dates in
#   FD_USER_RDN                RDN of the users branch (e.g. ou=users)
# Required env, set by the container's env file:
#   LDAP01_HOST, LDAP01_PORT, LDAP01_BASE_DN, LDAP01_ADMIN_DN, LDAP01_ADMIN_PASS
set -euo pipefail

uri="ldap://${LDAP01_HOST}:${LDAP01_PORT}"
base="${LDAP01_BASE_DN}"
schema_dir=/www/fusiondirectory/contrib/openldap
aclroles="ou=aclroles,${base}"
admin_role_dn="cn=admin,${aclroles}"
user_manager_role_dn="cn=user-manager,${aclroles}"
self_service_role_dn="cn=self-service,${aclroles}"
config_dn="cn=config,ou=fusiondirectory,${base}"

ldap() {
  local tool="$1"
  shift
  "$tool" -x -H "$uri" -D "$LDAP01_ADMIN_DN" -y <(printf %s "$LDAP01_ADMIN_PASS") "$@"
}

found() {
  [ "$(ldap ldapsearch -LLL -o ldif-wrap=no -b "$1" -s base "(objectClass=*)" dn 2>/dev/null | grep -c '^dn:')" -gt 0 ]
}

absent() {
  local rc=0
  ldap ldapsearch -LLL -b "$1" -s base "(objectClass=*)" 1.1 >/dev/null 2>&1 || rc=$?
  case "$rc" in
    0) return 1 ;;
    32) return 0 ;;
    *)
      echo "cannot tell whether ${1} exists: ldapsearch exited ${rc}" >&2
      exit "$rc"
      ;;
  esac
}

add_absent() {
  local dn="$1"
  local ldif
  ldif="$(cat)"
  if found "$dn"; then
    return 0
  fi
  ldap ldapadd >/dev/null <<<"$ldif"
  echo "added ${dn}"
}

b64() {
  printf %s "$1" | base64 | tr -d '\n'
}

add_role() {
  local dn="$1" cn="$2" description="$3" template="$4"
  add_absent "$dn" <<LDIF
dn: ${dn}
objectClass: top
objectClass: gosaRole
cn: ${cn}
description: ${description}
gosaAclTemplate: ${template}
LDIF
}

filter_escape() {
  printf %s "$1" | sed -e 's/\\/\\5c/g' -e 's/\*/\\2a/g' -e 's/(/\\28/g' -e 's/)/\\29/g' -e 's/%/\\25/g'
}

# Args:
#   $1 role DN, $2 member DN
#   $3 ACL type (subtree or base)
#   $4 optional target filter; limits the rule to the entries below the base DN that match it.
grant() {
  local role="$1" member="$2" type="$3" targetfilter="${4-}"
  local acl key base_entry state stale stale_lines
  key=":${type}:$(b64 "$role"):$(b64 "$member")"
  acl="$key"
  if [ -n "$targetfilter" ]; then
    acl="${key}:$(b64 '(objectClass=*)'):$(b64 "$targetfilter")"
  fi
  base_entry="$(ldap ldapsearch -LLL -o ldif-wrap=no -b "$base" -s base "(objectClass=*)" objectClass gosaAclEntry)"
  state="$(awk -v acl="$acl" -v key="$key" '
    /^gosaAclEntry: / {
      entry = substr($0, 15)
      rest = substr(entry, index(entry, ":"))
      if (rest == acl) {
        print "found"
      } else if (index(rest, key) == 1 && (length(rest) == length(key) || substr(rest, length(key) + 1, 1) == ":")) {
        print "stale " entry
      }
    }' <<<"$base_entry")"
  stale="$(sed -n 's/^stale //p' <<<"$state")"
  if grep -q -x found <<<"$state" && [ -z "$stale" ]; then
    return 0
  fi
  {
    echo "dn: ${base}"
    echo "changetype: modify"
    if ! grep -q -i -x 'objectClass: gosaAcl' <<<"$base_entry"; then
      echo "add: objectClass"
      echo "objectClass: gosaAcl"
      echo "-"
    fi
    if [ -n "$stale" ]; then
      echo "delete: gosaAclEntry"
      mapfile -t stale_lines <<<"$stale"
      printf 'gosaAclEntry: %s\n' "${stale_lines[@]}"
    fi
    if ! grep -q -x found <<<"$state"; then
      if [ -n "$stale" ]; then
        echo "-"
      fi
      echo "add: gosaAclEntry"
      echo "gosaAclEntry: $(awk -F'[: ]+' '/^gosaAclEntry: / && $2 + 1 > next_priority { next_priority = $2 + 1 } END { print next_priority + 0 }' <<<"$base_entry")${acl}"
    fi
  } | ldap ldapmodify >/dev/null
  echo "granted ${role} to ${member}"
}

revoke_stale() {
  local entry priority type role members filter member dn kept removed
  local -a listed
  while IFS= read -r entry; do
    IFS=: read -r priority type role members filter <<<"$entry"
    case "$type" in
      one | base | sub | psub | subtree) ;;
      *) continue ;;
    esac
    IFS=, read -r -a listed <<<"$members"
    kept=""
    removed=""
    for member in "${listed[@]}"; do
      dn="$(printf %s "$member" | base64 -d)"
      if absent "$dn"; then
        removed="${removed:+${removed} }${dn}"
      else
        kept="${kept:+${kept},}${member}"
      fi
    done
    if [ -z "$removed" ]; then
      continue
    fi
    {
      echo "dn: ${base}"
      echo "changetype: modify"
      echo "delete: gosaAclEntry"
      echo "gosaAclEntry: ${entry}"
      if [ -n "$kept" ]; then
        echo "-"
        echo "add: gosaAclEntry"
        echo "gosaAclEntry: ${priority}:${type}:${role}:${kept}${filter:+:${filter}}"
      fi
    } | ldap ldapmodify >/dev/null
    echo "revoked ACL entry ${priority} from ${removed}"
  done < <(ldap ldapsearch -LLL -o ldif-wrap=no -b "$base" -s base "(objectClass=*)" gosaAclEntry | sed -n 's/^gosaAclEntry: //p')
}

reconcile() {
  local dn="$1" attribute="$2" value="$3"
  local current
  current="$(ldap ldapsearch -LLL -o ldif-wrap=no -b "$dn" -s base "(objectClass=*)" "$attribute")"
  if grep -q -x -F "${attribute}: ${value}" <<<"$current"; then
    return 0
  fi
  printf 'dn: %s\nchangetype: modify\nreplace: %s\n%s: %s\n' "$dn" "$attribute" "$attribute" "$value" | ldap ldapmodify >/dev/null
  echo "set ${attribute} of ${dn} to ${value}"
}

loaded="$(ldap ldapsearch -LLL -o ldif-wrap=no -b cn=schema,cn=config -s one dn)"
for schema in core-fd core-fd-conf ldapns template-fd; do
  if ! grep -q -E "^dn: cn=\{[0-9]+\}${schema}," <<<"$loaded"; then
    schema2ldif "${schema_dir}/${schema}.schema" | ldap ldapadd >/dev/null
    echo "inserted schema ${schema}"
  fi
done

add_absent "$aclroles" <<LDIF
dn: ${aclroles}
objectClass: organizationalUnit
ou: aclroles
LDIF

add_role "$admin_role_dn" admin "Gives all rights on all objects" "0:all;cmdrw"
add_role "$user_manager_role_dn" user-manager "Gives all rights on users in the given branch" "0:user/user;cmdrw,user/posixAccount;cmdrw"
add_role "$self_service_role_dn" self-service "Allows users to edit their own information" "0:user/user;srw,user/posixAccount;srw"

revoke_stale
user_rdn_attribute="${FD_USER_RDN%%=*}"
user_rdn_value="${FD_USER_RDN#*=}"
privileged_members="(!(memberOf=$(filter_escape "$FD_ADMINISTRATOR_GROUP_DN")))"
IFS=';' read -r -a editor_groups <<<"$FD_DIRECTORY_EDITOR_GROUP_DNS"
for group_dn in "${editor_groups[@]}"; do
  privileged_members+="(!(memberOf=$(filter_escape "$group_dn")))"
done
manageable_users="(&(objectClass=inetOrgPerson)(!(entryDN=$(filter_escape "$FD_ADMIN_DN")))${privileged_members})"
users_container="(&(objectClass=organizationalUnit)(${user_rdn_attribute}=$(filter_escape "$user_rdn_value")))"

grant "$admin_role_dn" "$FD_ADMIN_DN" subtree
grant "$admin_role_dn" "$FD_ADMINISTRATOR_GROUP_DN" subtree
grant "$user_manager_role_dn" "$FD_USER_MANAGER_GROUP_DN" subtree "$manageable_users"
grant "$user_manager_role_dn" "$FD_USER_MANAGER_GROUP_DN" base "$users_container"
grant "$self_service_role_dn" "$FD_SELF_SERVICE_GROUP_DN" subtree

add_absent "ou=fusiondirectory,${base}" <<LDIF
dn: ou=fusiondirectory,${base}
objectClass: organizationalUnit
ou: fusiondirectory
LDIF

add_absent "$config_dn" <<LDIF
dn: ${config_dn}
objectClass: fusionDirectoryConf
objectClass: fusionDirectoryPluginsConf
cn: config
fdTheme: ${FD_THEME}
fdTimezone: ${FD_TIMEZONE}
fdLoginAttribute: ${FD_LOGIN_ATTRIBUTE}
fdLoginMethod: ${FD_LOGIN_METHOD}
fdHttpHeaderAuthHeaderName: ${FD_HTTP_HEADER_NAME}
fdAccountPrimaryAttribute: ${FD_LOGIN_ATTRIBUTE}
fdUserRDN: ${FD_USER_RDN}
fdGroupRDN: ${FD_GROUP_RDN}
fdOGroupRDN: ${FD_OGROUP_RDN}
fdAclRoleRDN: ou=aclroles
fdCnPattern: %givenName% %sn%
fdGivenNameRequired: TRUE
fdStrictNamingRules: TRUE
fdPasswordDefaultHash: ssha
fdForcePasswordDefaultHash: FALSE
fdModificationDetectionAttribute: entryCSN
fdLdapSizeLimit: 200
fdForceSSL: FALSE
fdWarnSSL: TRUE
fdSchemaCheck: TRUE
fdLogging: TRUE
fdDisplayErrors: FALSE
fdListSummary: TRUE
fdSessionLifeTime: 3600
fdEnableSnapshots: TRUE
fdEnableAutomaticSnapshots: FALSE
fdSnapshotBase: ou=snapshots,${base}
fdIdAllocationMethod: traditional
fdMinId: 100
fdUidNumberBase: 1100
fdGidNumberBase: 1100
LDIF

reconcile "$config_dn" fdLoginMethod "$FD_LOGIN_METHOD"
reconcile "$config_dn" fdHttpHeaderAuthHeaderName "$FD_HTTP_HEADER_NAME"

add_absent "ou=locks,ou=fusiondirectory,${base}" <<LDIF
dn: ou=locks,ou=fusiondirectory,${base}
objectClass: organizationalUnit
ou: locks
LDIF

add_absent "ou=snapshots,${base}" <<LDIF
dn: ou=snapshots,${base}
objectClass: organizationalUnit
ou: snapshots
LDIF
