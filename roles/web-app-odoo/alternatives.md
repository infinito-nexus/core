# Odoo: prefer ERPNext 🧾

[ERPNext](../web-app-erpnext/README.md) is the preferred ERP of Infinito.Nexus. New deployments SHOULD choose ERPNext over Odoo. This page explains why, compares the two roles and maps every Odoo surface of this role to its replacement.

## Support status ⚠️

Odoo was deprecated in [#3348](https://github.com/infinito-nexus/core/pull/3348). On 2026-12-07 the maintainers decided to keep supporting this role **temporarily** at lifecycle `beta`, so CI deploys and tests it again. That decision is provisional and may be reverted.

The Infinito.Nexus team gives **no guarantee** for this role, in particular none for the security of its upstream modules or how quickly security fixes reach it. Deploy it at your own risk.

## Why ERPNext is preferred 🔍

This role depends on community modules of the [Odoo Community Association (OCA)](https://odoo-community.org/), above all the `fs_storage` and `fs_attachment` modules that back the S3 attachment store. The [OCA AI policy](https://github.com/OCA/.github/blob/master/AI_POLICY.md) forbids naming an AI tool in `Co-authored-by:` and leaves disclosure to an optional trailer. Under that policy, the authorship record of AI-assisted code names a human alone.

Infinito.Nexus develops with AI assistance and records that co-authorship openly. It cannot contribute upstream under the OCA rule. [OCA/storage#703](https://github.com/OCA/storage/pull/703), the forward port of the storage modules this role needs, was blocked for exactly this reason.

The policy affects security directly:

- **Security fixes:** Infinito.Nexus cannot send AI-assisted security fixes for these modules upstream. Fixes depend on the OCA maintainers' own capacity and schedule.
- **Ports and new features:** version ports and further development of the modules cannot be driven forward with AI assistance from this project. The role can fall behind new Odoo releases.
- **No downstream patch carrying:** the team does not maintain forked OCA modules. A vulnerability that upstream does not fix stays open in this role.

ERPNext has none of these constraints. Its upstream accepts contributions under its own licence terms, and this platform pins and updates the version it runs like every other role.

## Comparison ⚖️

| Aspect | ERPNext | Odoo (this role) |
|---|---|---|
| Infinito.Nexus support | preferred, maintained | temporary `beta`, no guarantee |
| Upstream contributions from this project | possible | blocked by the OCA AI policy for the modules this role needs |
| Security fixes for required add-ons | upstream and this project | OCA maintainers only |
| Company, fiscal year and tax seeding on deploy | yes (Company, fiscal year, VAT 19 %, 7 %, 20 %, Reverse Charge, Export, cash account) | none |
| Keycloak groups mapped onto app roles | deferred: the deploy stores the group-to-role map, but no login hook applies it yet, so roles are assigned manually | no |
| S3 offload of attachments | no, attachments stay in the backed-up volume | yes, through OCA `fs_attachment_s3` |
| HR (leave, payroll, recruiting) | needs Frappe HRMS added to the image | Odoo HR modules exist, but this role installs none |
| Licence | GPL-3.0 | LGPL-3.0 (Community edition) |

## Migration to ERPNext 🔀

ERPNext covers the ERP core of this role on its own; the other Infinito.Nexus apps cover what Odoo bundles beyond it. Every row names the Odoo surface this role actually ships, its replacement, and the gap that remains.

| Odoo surface in this role | Replacement | How it replaces it | Gap |
|---|---|---|---|
| `crm` | [ERPNext](../web-app-erpnext/README.md) CRM | Lead, Opportunity, Customer and Prospect doctypes with pipeline and conversion into quotations | none for the ERP pipeline; [EspoCRM](../web-app-espocrm/README.md) or [SuiteCRM](../web-app-suitecrm/README.md) when a standalone sales CRM is wanted |
| `contacts` | [ERPNext](../web-app-erpnext/README.md) | Contact, Address, Customer and Supplier records shared by every ERPNext module | none |
| `sale_management` | [ERPNext](../web-app-erpnext/README.md) Selling | Quotation, Sales Order, Delivery Note and Sales Invoice in one chain | none |
| `account` | [ERPNext](../web-app-erpnext/README.md) Accounting | chart of accounts, journal and payment entries, bank reconciliation, multi-currency, multi-company | none; this role seeds no company or taxes at all |
| `stock` | [ERPNext](../web-app-erpnext/README.md) Stock | warehouses, stock entries, batch and serial numbers, pick lists, barcodes, reorder levels | none; [Snipe-IT](../web-app-snipe-it/README.md) for IT asset tracking |
| `project` | [ERPNext](../web-app-erpnext/README.md) Projects | Project, Task and Timesheet with billing of timesheets into Sales Invoices | Gantt and agile boards: [OpenProject](../web-app-openproject/README.md) or [Taiga](../web-app-taiga/README.md) |
| `website` | [WordPress](../web-app-wordpress/README.md), [Joomla](../web-app-joomla/README.md) or [Hugo](../web-app-hugo/README.md) | dedicated CMS with SSO; ERPNext itself still serves web pages and web forms | none |
| website shop (README feature, no module installed) | [Shopware](../web-app-shopware/README.md); [Pretix](../web-app-pretix/README.md) for tickets | dedicated storefront with OIDC admin login | none; this role installs no e-commerce module |
| `mail` | [ERPNext](../web-app-erpnext/README.md) `email_account` addon | outbound Email Account against the platform SMTP endpoint | inbound IMAP into Communication is a deferred follow-up |
| `auth_oauth` (Keycloak SSO) | [ERPNext](../web-app-erpnext/README.md) `social_login_key` addon | Frappe Social Login Key against the shared Keycloak client | per-login mapping of Keycloak groups onto ERPNext roles is a deferred follow-up: the deploy stores the map, but nothing applies it at sign-in, so ERPNext roles are assigned manually; this role maps no roles either |
| LDAP login (`res_company_ldap`) | [ERPNext](../web-app-erpnext/README.md) LDAP Settings | LDAP Settings doctype configured when `svc-db-openldap` is present | login with user auto-creation is a deferred follow-up; until then sign in through Keycloak, which federates the same directory |
| S3 attachments (`fs_attachment_s3`) | [Nextcloud](../web-app-nextcloud/README.md) or [OpenCloud](../web-app-opencloud/README.md) for documents | ERPNext keeps attachments in its own volume, backed up like every other volume | no S3 offload for ERPNext attachments yet |
| `nextcloud_odoo_integration` (disabled, paid Odoo Apps store) | [Nextcloud](../web-app-nextcloud/README.md) | files and documents live in Nextcloud directly | none; the bridge was never enabled |
| Discuss and live chat (README feature) | [Matrix](../web-app-matrix/README.md), [Mattermost](../web-app-mattermost/README.md) | dedicated chat with SSO | none |
| Marketing (README feature, no module installed) | [Listmonk](../web-app-listmonk/README.md), [OpenPost](../web-app-openpost/README.md), [Matomo](../web-app-matomo/README.md) | newsletters, social publishing and analytics | none |
| HR (README feature, no module installed) | none yet | Frappe HRMS ships as a separate app outside the `frappe/erpnext` image | leave, payroll and recruiting need HRMS added to the image |
| Automation rules | [n8n](../web-app-n8n/README.md); ERPNext Server Scripts behind `services.erpnext.server_scripts` | workflow automation across apps | none |

The data itself moves by export and import: export customers, suppliers, items, the chart of accounts and open documents from Odoo as CSV and load them through ERPNext's Data Import tool; closed fiscal years stay readable in the Odoo backup.
