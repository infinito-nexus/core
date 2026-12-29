# Upgrade

## From 17.0.0 and older

With `sso` or `ldap` on, the first deploy turns every EspoCRM administrator that is not in the `administrator` group of `web-app-espocrm` into a regular user.
Only the platform administrator keeps its right without the group.

Before the update, give everybody who administers EspoCRM that role, see [RBAC](../../docs/administration/configuration/rbac.md).
The username there has to be the one of the EspoCRM account.
Without `svc-db-openldap` a deploy reads the role from the inventory only and does not see the groups in Keycloak. Set `users.<name>.application_roles.web-app-espocrm: [administrator]` there as well.
If you missed somebody, add them and deploy again.

The account `administrator` gets a random password when another account becomes the platform administrator beside it, also when a person signs in with it.
The platform administrator can set a new one.
