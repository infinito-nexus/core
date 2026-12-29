# Upgrade

## From 17.0.0 and older

The first deploy deactivates every Magento admin account that is not in the `administrator` group of `web-app-magento`, also the ones somebody made by hand in the backend.
Only the platform administrator stays without the group.

Before the update, give everybody who works in the backend that role, see [RBAC](../../docs/administration/configuration/rbac.md).
The username there has to be the one of the admin account.
Without `svc-db-openldap` a deploy reads the role from the inventory only and does not see the groups in Keycloak. Set `users.<name>.application_roles.web-app-magento: [administrator]` there instead.
If you missed somebody, add them and deploy again: the accounts are deactivated, not deleted, and the deploy activates them again.
