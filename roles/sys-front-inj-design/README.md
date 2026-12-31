# Corporate Design Injection for NGINX

## Description

This Ansible role injects the corporate design into every NGINX-served application whose `design` service is enabled.
It derives the design tokens from the single base color in `web-svc-design` through the [design_palette](../../plugins/lookup/design_palette.py) lookup (OKLCH, WCAG 2.2 contrast by construction) and maps them onto Bootstrap and common app variables.

## Overview

The role renders the shared `default.css` and `bootstrap.css` once per deployment onto the CDN, links them with a cache-busting version, and adds the role's own `style.css` and `design.js` when the role ships them.
The role's `style.css` is rendered per vhost and stored once per network the role is served on: the first network keeps `style.css`, every further one gets `<label>-style.css` (for example `onion-style.css`), and each vhost links the file of its own network.
Light and dark tokens switch with `prefers-color-scheme`; a role mirrors an app-native theme switch through `<html data-design-theme="light|dark">`.
While the sky stands behind an app, the role also brings landscape and weather behind it, after the page is usable; [sky.md](../../docs/administration/configuration/sky.md) names what loads and how to switch it off.
The `--design-*` tokens alone live in [tokens.css.j2](templates/css/tokens.css.j2), which `default.css` includes. A role that serves the tokens on a page without design injection renders that template itself with `CSS_PALETTE` and `CSS_FONT`, so the tokens keep one source.

## Purpose

The goal of this role is to provide a **single source of truth for theming** across your infrastructure.  
It makes all applications feel like part of the same ecosystem, visually and functionally.

## Features

- 🎨 **Semantic design tokens** derived from one base color in OKLCH
- ♿ **WCAG 2.2 contrast** guaranteed for text, links, controls and status colors
- 📁 **Unified CSS Base Configuration** deployment for all NGINX applications
- 🌒 **Dark mode** via `prefers-color-scheme` or an app-native switch
- 🧩 **Design script channel** for a role's `design.js`, behind the per-app `INFINITO_DESIGN` config
- 🚫 **No duplication** – tasks run once per deployment
- ⏱️ **Versioning logic** to bust browser cache
- 🎯 **Bootstrap override compatibility**
- 🧩 **Theme support for Keycloak, Nextcloud, Gitea, LAM, Peertube, and more**
