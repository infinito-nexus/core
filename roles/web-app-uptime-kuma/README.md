# Uptime Kuma

## Description

[Uptime Kuma](https://uptimekuma.org/) is a self-hosted monitor that asks each watched address at a fixed interval whether it still answers, keeps the history and shows both on a dashboard and on simple status pages.

## Overview

This role deploys Uptime Kuma with Docker Compose or Docker Swarm, stores its data in MariaDB and keeps one monitor for every deployed app that has a domain.
The proxy signs people in and admits only the administrators of this role.
A status page lists all watched apps and stays closed to visitors until the operator opens it.

## Features

- **One monitor per app:** Every deploy that includes this role adds the missing monitors, repairs changed ones and removes those of apps that are gone, together with their history. A deploy without a change changes nothing.
- **Own monitors stay:** The deploy touches only monitors whose description starts with `Managed by the deploy:`. Monitors, groups and pages made by hand are kept.
- **Status page for visitors:** One setting opens the page without sign-in. The page shows names and states of the managed monitors, never their addresses.
- **Single sign-on:** The proxy admits the `administrator` group of this role, and the app asks for no second password.
- **Mail alerts:** The platform administrator gets a mail when an app goes down, sent over the shared mail service. Each own monitor chooses its alerts itself.
- **Shared database:** Settings and history live in the central MariaDB and are part of its backup.

## Showing the page to customers

Set this in the inventory and deploy the role again:

```yaml
applications:
  web-app-uptime-kuma:
    services:
      uptime-kuma:
        status_page:
          public: true
          hidden:
            - web-app-phpmyadmin
```

The page opens at `https://status.<your domain>/status/default`.
Give visitors this full address, because `https://status.<your domain>` leads to the sign-in.

- Every watched app appears on it by itself, internal tools too. List the role under `hidden` to keep an app off the page; it stays watched.
- An address of your own monitor appears only when you switch on its link on the page.
- Each deploy sets the title, the logo and the refresh time again. Your groups, their order, the description and the footer stay.
- The bar of the platform links to your imprint and your privacy notice, on this page and on the dashboard.
- When the server itself is down, the page is down as well and no mail leaves it. Watch the server from outside if you need to know that.

## What is watched

The deploy watches each `web-app-*` role that serves a domain of its own on the same host, at the first domain it serves.
Apps on other hosts of the inventory are not watched. An app that moves to another host loses its monitor and the history with it.
It does not watch `web-svc-*` roles, databases or further domains of the same app.

With Prometheus in the deploy, a monitor asks the readiness address of every app Prometheus probes.
For all other apps it asks the front page. For an app behind the sign-in this proves only that the sign-in answers.

An app counts as down after three failed checks, one minute apart.
During the first deploy an app can show as pending or down until it has started.

## Who gets in

To admit a person, add them to the group `/roles/web-app-uptime-kuma/administrator`, as described in [RBAC](../../docs/administration/configuration/rbac.md).
A member can change every monitor and can let a monitor ask internal addresses of the server, so admit only people you trust with that.

A person who leaves the group or signs out loses an open dashboard after at most five minutes, because the app ends each connection by then and the browser has to pass the proxy again.

Without the single sign-on service, the app's own sign-in is on, with the name and password of the platform administrator.
Switch off a second factor in the app before you go that way, because the deploy cannot answer it and stops.

## Personal data

- The app stores the name and password hash of its one account and the mail address of the platform administrator.
- It keeps single results for about a day, and changes of state and daily figures for 365 days. The days are a setting of the app.
- Visitors of the open page get no cookie from the app and load nothing from a foreign host. The proxy logs their request as for every other app, and Matomo counts them when it is part of the deploy.
- At its very first start the app asks `uptime.kuma.pet` for a newer version once. The deploy then switches this off.

## Backup and rollback

The volume `uptime_kuma_data` holds uploaded logos and `db-config.json`, which contains the database password. Treat a backup of it as a secret.
A new version changes the database when it starts, so going back to an older version needs the database dump of that older version.

## Developer notes

Settings, ports and the image pin live in [services.yml](./meta/services.yml).
[variants.yml](./meta/variants.yml) holds two tested combinations: the first runs with every shared service and the open status page, the second without the gate, so the app's own sign-in guards it.

The app offers no single sign-on, only a switch that turns its own sign-in off.
[gate.js](./files/javascript/gate.js) is loaded before the app and ties that switch to the proxy, which adds a secret header behind its sign-in.
Without that header the app refuses its socket interface, its metrics, its badges and every status page but the open one.
Without the gate the app's own sign-in comes back together with its container.
In both cases only the deploy creates the first account, and nobody can open the app's own tunnel.
With its own sign-in off the app also hides its sign-out, so [javascript.js.j2](./templates/javascript.js.j2) adds an entry that ends the session at the proxy: in the account menu, and on a phone in the header.
The file replaces functions of the app, so run its tests and the specs after each new version of the image.
A bundled library asks for the global object through `Function("return this")` before it falls back to `window`. The security policy blocks that, and the check of the policy fails the deploy over it. The injected script therefore answers this one question itself, in every variant, and leaves all other evaluated code to the policy.
The status page carries its data inline and asks the server for it when the browser refuses. The policy blocks that inline script, and the spec of the page expects it.

[reconcile.js](./files/javascript/reconcile.js) runs inside the container at the end of a deploy, talks to the app over its own interface and compares the wanted monitors with the existing ones before it writes.

## Further resources

- [Uptime Kuma Official Website](https://uptimekuma.org/)
- [Uptime Kuma GitHub Repository](https://github.com/louislam/uptime-kuma)
- [Uptime Kuma Wiki](https://github.com/louislam/uptime-kuma/wiki)

## Network origins

Uptime Kuma builds its links relative to the address the browser asked for, so the same container serves every network the proxy publishes.

## Persona contract opt-outs

The gate admits only the `administrator` group of this role ([services.yml](./meta/services.yml)), so `biber` is refused before Uptime Kuma answers.
[playwright.env.j2](./templates/playwright.env.j2) therefore declares `PERSONA_BIBER_BLOCKED=true`, and `test-biber-denied.js` proves the refusal.
