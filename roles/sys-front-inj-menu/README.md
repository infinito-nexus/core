# Platform Bar Injection

## Description

The platform bar of [web-svc-menu](../web-svc-menu/) brings the dashboard menu and the legal links to the bottom of every page of an Infinito.Nexus instance.

## Overview

[sys-front-inj-all](../sys-front-inj-all/) includes this role for every vhost of an application whose `services.menu.enabled` is on. It adds three tags before `</body>`: the menu file of the network of the vhost, the bar script, and one line that starts the bar folded or open as `services.menu.folded` of the application says. The snippet holds no menu entry, so it is the same few bytes on every page.

## Features

- **Same origin:** the files load from the CDN path every vhost serves, so no other host is contacted.
- **Content security policy:** the start line is added to the `script-src-elem` hashes of the vhost.
- **Per network:** an onion vhost loads the menu file whose links point at the onion addresses.
