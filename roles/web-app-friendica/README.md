# Friendica

## Description

Empower your decentralized social networking with Friendica, a platform designed to foster communication and community building with ease. Experience a robust, containerized deployment that streamlines installation, configuration, and maintenance for your Friendica instance.

## Overview

This role deploys Friendica using Docker, managing the Friendica application container alongside a central MariaDB instance. It provides tools for full resets, manual and automatic database reinitialization, email and general configuration debugging, and autoinstall processes, all to ensure your Friendica installation remains reliable and easy to maintain.

## Features

- **Decentralized Social Networking:** Facilitate a distributed network for seamless peer-to-peer communication.
- **Containerized Deployment:** Leverage Docker for streamlined setup, management, and scalability.
- **Robust Reset and Recovery Tools:** Easily reset and reinitialize both the application and its underlying database.
- **Configuration Debugging:** Quickly inspect environment variables, volume data, and configuration files to troubleshoot issues.
- **Autoinstall Capability:** Automate initial installation steps to rapidly deploy a working Friendica instance. A first start that was cut short before the installer wrote `config/local.config.php` is repeated at the next start.
- **LDAP Account Creation:** `ldapauth` creates the Friendica account on the first LDAP login and names it with the directory's full name.
- **Managed log settings:** [`meta/forms.yml`](./meta/forms.yml) declares `debugging` and `loglevel` (Admin > Logs), which follow the platform debug switch and reach `FRIENDICA_DEBUGGING` and `FRIENDICA_LOGLEVEL` only through the form sink. Friendica keeps every setting an environment variable sets read-only: the page disables the field and names the environment variable, and a save skips it.
- **Picture size limit:** The deploy sets the maximum image size (Admin > Site) to `upload.image_max_size` of [`meta/services.yml`](./meta/services.yml) while Friendica still uses the limit it ships (800000 bytes), and keeps every other value. After the first deploy the limit is changed in Admin > Site, a new value in the inventory does not arrive any more. To keep the limit Friendica ships, set `800000` in the inventory; `0` switches the limit off. Friendica applies the limit to the file it receives and again to its own re-encoded copy, which can be larger, and scales a copy above the limit down. It keeps the pictures in MariaDB, so a higher limit grows the database and its backup dump, needs more PHP memory per picture and has to stay well below the server's `max_allowed_packet`.
- **Site Administrators:** `config.admin_email` lists the platform administrator and every member of the `administrator` role group, so these accounts reach the admin panel.

## Addons

Role-level extensions are declared in `meta/addons/`
(unified addon contract, requirement 026):

| Addon | Mechanism | Default state | Bridges |
|-------|-----------|---------------|---------|
| `ldapauth` | `addon` | enabled whenever the `ldap` service is present (`svc-db-openldap` co-deployed) | `ldap` → `svc-db-openldap` |

`ldapauth` is the only path that materialises a `friendica.user` row, so its enablement derives directly from the `ldap` service flag.
The oauth2-proxy `sso` gate in front of the vhost is a front-door auth gate, not an addon bridge, and stays in [`meta/services.yml`](./meta/services.yml).
The LDAP login path is covered by the existing LDAP Playwright spec (requirement 018), so no addon-specific spec is added.

## Further Resources

- [Friendica Docker Hub](https://hub.docker.com/_/friendica)
- [Friendica Installation Documentation](https://wiki.friendi.ca/docs/install)
- [Friendica GitHub Repository](https://github.com/friendica/docker)
- [Relevant Issue Tracker](https://github.com/friendica/friendica/issues)
- [Corporate design review: screenshots in light, dark, desktop and mobile](https://claude.ai/artifact/8fsE8Lxv5EyiMkLs5zweTt)
