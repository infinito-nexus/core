# OpenResty

This role deploys an OpenResty container via Docker Compose, validates its configuration, and restarts it on changes.

## Description

- Runs an OpenResty container in host network mode  
- Mounts NGINX configuration and Let’s Encrypt directories  
- Validates the OpenResty (NGINX) configuration before any restart  
- Restarts the container only if the configuration is valid  

## Overview

1. Loads the base Docker Compose setup  
2. Adds the OpenResty service  
3. Defines handlers to validate and restart the container  
4. Triggers a restart on configuration changes  

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.
- **Check page against crawlers:** While an application on the host switches `crawlers.check.enabled` on, the service `anubis` runs beside the proxy and answers it over a socket file. It has no port and no root rights, and its file system is read-only. In Compose it has no network either; Swarm cannot switch the network of a service off. See [sys-front-crawlers](../sys-front-crawlers/README.md) for the rules, the free ways and what it stores about visitors.

## Check page

[Anubis](https://github.com/TecharoHQ/anubis) by Techaro stands under the MIT licence (Copyright 2025 Xe Iaso).

The role builds `anubis_custom` from the published image: [files/anubis/Dockerfile](files/anubis/Dockerfile) puts the program of that image on the base image of the proxy, because the published one has no shell to remove a socket file a stopped container left behind. [files/anubis/policy.yml](files/anubis/policy.yml) names the search engines that pass because their published addresses prove them, and gives everybody else the same check. It refuses nobody by name and asks no outside service. An engine that proves itself only over DNS, like Yandex, stays out: a slow DNS answer would let everybody pass who calls themselves by its name.

The authors ask that their name and picture stay on the page, so the proxy leaves both there. It adds a text for every picture, reads the state of the check out to screen readers and shows the way to sign in.

## Further Reading

- [OpenResty Docker Hub](https://hub.docker.com/r/openresty/openresty)  
- [OpenResty Official Documentation](https://openresty.org/)  
- [Ansible Docker Compose Role on Galaxy](https://galaxy.ansible.com/)  
