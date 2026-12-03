# Odoo ERP

> **Deprecated.** Infinito.Nexus no longer supports Odoo; only branch runs still deploy this role, and the `INFINITO_LIFECYCLES` envelope of upstream `main` leaves it out (`deprecated` in [meta/lifecycle.yml](../../meta/lifecycle.yml)). Its successor is [ERPNext](../web-app-erpnext/README.md). New deployments MUST NOT adopt Odoo and existing ones MUST migrate; [Migration to ERPNext](#migration-to-erpnext) maps every Odoo surface of this role to its replacement. The reason is [OCA/storage#703](https://github.com/OCA/storage/pull/703): the [OCA AI policy](https://github.com/OCA/.github/blob/master/AI_POLICY.md) forbids naming an AI tool in `Co-authored-by:` and makes its disclosure an optional trailer, so the authorship record of AI-assisted code names a human alone. Infinito.Nexus records AI co-authorship openly and cannot contribute upstream under that rule.

## Description

Deploy and manage [Odoo](https://www.odoo.com/), a comprehensive open-source enterprise resource planning (ERP) solution within the Infinito.Nexus ecosystem. Odoo provides a fully integrated suite of business applications including CRM, sales, inventory, accounting, HR, marketing, and website tools.

## Migration to ERPNext

ERPNext covers the ERP core of this role on its own; the other Infinito.Nexus apps cover what Odoo bundles beyond it. Every row names the Odoo surface this role actually ships, its replacement, and the gap that remains.

| Odoo surface in this role | Replacement | How it replaces it | Gap |
|---|---|---|---|
| `crm` | [ERPNext](../web-app-erpnext/README.md) CRM | Lead, Opportunity, Customer and Prospect doctypes with pipeline and conversion into quotations | none for the ERP pipeline; [EspoCRM](../web-app-espocrm/README.md) or [SuiteCRM](../web-app-suitecrm/README.md) when a standalone sales CRM is wanted |
| `contacts` | [ERPNext](../web-app-erpnext/README.md) | Contact, Address, Customer and Supplier records shared by every ERPNext module | none |
| `sale_management` | [ERPNext](../web-app-erpnext/README.md) Selling | Quotation, Sales Order, Delivery Note and Sales Invoice in one chain | none |
| `account` | [ERPNext](../web-app-erpnext/README.md) Accounting | chart of accounts, journal and payment entries, bank reconciliation, multi-currency, multi-company; every deploy seeds the Company, the fiscal year, the VAT 19 %, 7 %, 20 %, Reverse Charge and Export accounts and a cash account | none; this role seeds no company or taxes at all |
| `stock` | [ERPNext](../web-app-erpnext/README.md) Stock | warehouses, stock entries, batch and serial numbers, pick lists, barcodes, reorder levels | none; [Snipe-IT](../web-app-snipe-it/README.md) for IT asset tracking |
| `project` | [ERPNext](../web-app-erpnext/README.md) Projects | Project, Task and Timesheet with billing of timesheets into Sales Invoices | Gantt and agile boards: [OpenProject](../web-app-openproject/README.md) or [Taiga](../web-app-taiga/README.md) |
| `website` | [WordPress](../web-app-wordpress/README.md), [Joomla](../web-app-joomla/README.md) or [Hugo](../web-app-hugo/README.md) | dedicated CMS with SSO; ERPNext itself still serves web pages and web forms | none |
| website shop (README feature, no module installed) | [Shopware](../web-app-shopware/README.md); [Pretix](../web-app-pretix/README.md) for tickets | dedicated storefront with OIDC admin login | none; this role installs no e-commerce module |
| `mail` | [ERPNext](../web-app-erpnext/README.md) `email_account` addon | outbound Email Account against the platform SMTP endpoint | inbound IMAP into Communication is a deferred follow-up |
| `auth_oauth` (Keycloak SSO) | [ERPNext](../web-app-erpnext/README.md) `social_login_key` addon | Frappe Social Login Key against the shared Keycloak client, Keycloak groups mapped onto ERPNext roles on every login | none; ERPNext also maps roles, which this role does not |
| LDAP login (`res_company_ldap`) | [ERPNext](../web-app-erpnext/README.md) LDAP Settings | LDAP Settings doctype configured when `svc-db-openldap` is present | login with user auto-creation is a deferred follow-up; until then sign in through Keycloak, which federates the same directory |
| S3 attachments (`fs_attachment_s3`) | [Nextcloud](../web-app-nextcloud/README.md) or [OpenCloud](../web-app-opencloud/README.md) for documents | ERPNext keeps attachments in its own volume, backed up like every other volume | no S3 offload for ERPNext attachments yet |
| `nextcloud_odoo_integration` (disabled, paid Odoo Apps store) | [Nextcloud](../web-app-nextcloud/README.md) | files and documents live in Nextcloud directly | none; the bridge was never enabled |
| Discuss and live chat (README feature) | [Matrix](../web-app-matrix/README.md), [Mattermost](../web-app-mattermost/README.md) | dedicated chat with SSO | none |
| Marketing (README feature, no module installed) | [Listmonk](../web-app-listmonk/README.md), [OpenPost](../web-app-openpost/README.md), [Matomo](../web-app-matomo/README.md) | newsletters, social publishing and analytics | none |
| HR (README feature, no module installed) | none yet | Frappe HRMS ships as a separate app outside the `frappe/erpnext` image | leave, payroll and recruiting need HRMS added to the image |
| Automation rules | [n8n](../web-app-n8n/README.md); ERPNext Server Scripts behind `services.erpnext.server_scripts` | workflow automation across apps | none |

The data itself moves by export and import: export customers, suppliers, items, the chart of accounts and open documents from Odoo as CSV and load them through ERPNext's Data Import tool; closed fiscal years stay readable in the Odoo backup.

## Overview

This role automates the deployment of Odoo in a containerized Docker environment with PostgreSQL database integration, OIDC/LDAP authentication support, and full Infinito.Nexus stack integration including reverse proxy, CSP configuration, and centralized identity management.

## Purpose

The purpose of this role is to provide a hands-off, production-ready Odoo ERP deployment that integrates seamlessly with the Infinito.Nexus platform. Organizations can leverage Odoo's comprehensive business management capabilities while benefiting from centralized authentication, backup, monitoring, and security features.

## Features

- **CRM & Sales Management:**
  Track leads, opportunities, and customer relationships. Manage sales pipelines, quotations, and orders with full visibility into sales performance.

- **Accounting & Finance:**
  Handle invoicing, payments, bank reconciliation, and financial reporting. Supports multi-currency and multi-company operations.

- **Inventory & Warehouse:**
  Manage stock levels, transfers, and warehouse operations. Supports barcode scanning, batch picking, and advanced routing.

- **Website & E-Commerce:**
  Build and manage professional websites with integrated e-commerce capabilities, forms, and online payment processing.

- **Project Management:**
  Plan and track projects with Gantt charts, Kanban boards, and time tracking. Integrate with sales and invoicing for complete project billing.

- **Human Resources:**
  Manage employees, recruitment, expenses, leaves, and appraisals. Optional HR modules provide comprehensive workforce management.

- **Marketing & Automation:**
  Create email campaigns, marketing automation workflows, and social media management integrated with CRM data.

- **OIDC Authentication:**
  Single sign-on via Keycloak integration for seamless identity management across the Infinito.Nexus ecosystem.

- **LDAP Authentication:**
  Enterprise directory integration via OpenLDAP for organizations using traditional directory services.

- **WebSocket Support:**
  Real-time notifications and live chat capabilities through WebSocket connections.

- **S3 Attachment Storage:**
  With `web-svc-seaweedfs` in the inventory, the OCA modules `fs_attachment` and `fs_attachment_s3` route every `ir.attachment` written after the storage row is seeded into the role's own SeaweedFS bucket over the internal S3 endpoint with path-style addressing. Images below 50KB and the JS/CSS asset bundles stay in Postgres so list and kanban views keep reading them locally. `tasks/07_objstore.yml` runs from `tasks/03_install_modules.yml`, after the module install that creates `fs_storage` and before the restart whose `-u all` writes attachments through it, so the stored endpoint and keys are the ones the current inventory holds. It migrates nothing: whatever the database init and the module install wrote to the local filestore stays there.

## Modules

Odoo's functionality is delivered through a modular architecture. The following core modules are installed by default:

| Module | Description |
|--------|-------------|
| **crm** | Customer Relationship Management - track leads, opportunities, and customer interactions |
| **contacts** | Centralized contact management for customers, vendors, and partners |
| **sale_management** | Sales pipeline, quotations, orders, and invoicing workflows |
| **account** | Full accounting suite including invoicing, payments, and financial reporting |
| **website** | Website builder with drag-and-drop editor and SEO tools |
| **project** | Project management with Kanban boards, Gantt charts, and time tracking |
| **stock** | Inventory and warehouse management with barcode support |

Additional modules can be enabled by declaring them as `group: optional` addons in `meta/addons/`.

## Addons

Odoo modules are declared as addons in `meta/addons/` per the unified addon contract (requirement 026). The install path reads them from `applications.web-app-odoo.addons`.

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| crm | module | enabled (required) | none |
| contacts | module | enabled (required) | none |
| sale_management | module | enabled (required) | none |
| account | module | enabled (required) | none |
| website | module | enabled (required) | none |
| project | module | enabled (required) | none |
| stock | module | enabled (required) | none |
| auth_oauth | module | enabled whenever the `sso` service is present (`web-app-keycloak` co-deployed) | `sso` → `web-app-keycloak` |
| mail | module | enabled whenever the `email` service is present (`web-app-mailu` co-deployed) | `email` → `web-app-mailu` |
| nextcloud_odoo_integration | module | disabled | `nextcloud` → `web-app-nextcloud` |

All core modules carry `required: true` and `group: core`, so they are always installed. The `optional` group is empty today.

The bridging addons carry no `group`, so the generic `odoo -i <modules>` list leaves them alone: `auth_oauth` is installed by [`tasks/03_install_modules/module_ops.yml`](./tasks/03_install_modules/module_ops.yml) and provisioned by [`tasks/05_oidc.yml`](./tasks/05_oidc.yml), and `mail` arrives as a dependency of the core set while [`templates/odoo.conf.j2`](./templates/odoo.conf.j2) carries the partner SMTP endpoint. `nextcloud_odoo_integration` is distributed through the paid Odoo Apps store and therefore stays disabled until an operator stages a licensed copy into `files/addons/`.

## Deployment

Deploy Odoo using the standard Infinito.Nexus deployment command:

```bash
make compose-deploy mode=reinstall apps=web-app-odoo
```

For subsequent updates:

```bash
make compose-deploy mode=update apps=web-app-odoo
```

## Access

After deployment, Odoo is accessible at:

- **URL:** `odoo.erp.{DOMAIN}` (HTTPS)
- **Admin Login:** Uses configured administrator credentials
- **SSO Login:** "Login with SSO" button (when OIDC is enabled)

## Developer Notes

- The Odoo configuration file is templated to `/etc/odoo/odoo.conf`
- Custom addons can be placed in `files/addons/` and will be mounted at `/mnt/custom-addons`
- Database operations use the master password for security
- WebSocket connections are routed through port 8072

### HTTPS OAuth Redirect Fix

The role includes a custom `auth_oauth_https` addon that fixes OAuth redirect URIs when running behind a reverse proxy with TLS termination. The standard `auth_oauth` module may incorrectly generate HTTP redirect URIs. This addon overrides the behavior to use the `web.base.url` system parameter, ensuring HTTPS is always used.

### Inspecting the Container

```bash
make compose-exec
# Then inside the container:
odoo shell -d <database_name>
```

### Log Access

```bash
docker logs odoo -f
```

## Further Resources

- [Corporate design review: before/after screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/GwSV4V4SaWCZzhdkpCVmya)

## Persona contract opt-outs

The shared `biber` and `administrator` persona helpers are declared blocked in [templates/playwright.env.j2](./templates/playwright.env.j2). Odoo renders its SSO provider link only on `/web/login` inside the `.o_login_auth` container, not on the site root the persona helper starts from, and it exposes no in-app logout control — signing out means navigating to `/web/session/logout`. The full Keycloak round trip for both users is covered by the role's own `odoo: admin sso login, verify ui, logout` and `odoo: biber sso login, verify ui, logout` scenarios in [files/playwright/playwright.spec.js](./files/playwright/playwright.spec.js).
