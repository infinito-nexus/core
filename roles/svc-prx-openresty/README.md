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

## Further Reading

- [OpenResty Docker Hub](https://hub.docker.com/r/openresty/openresty)  
- [OpenResty Official Documentation](https://openresty.org/)  
- [Ansible Docker Compose Role on Galaxy](https://galaxy.ansible.com/)  

## Security Logging

The front proxy opts into Wazuh with rules (`services.wazuh`, rule block `101300`, `shared: false`, so it never pulls the Wazuh stack into the apps it serves). Every vhost sets `$infinito_app` to its `application_id` ([basic.conf.j2](../sys-svc-proxy/templates/vhost/basic.conf.j2), [ws_generic.conf.j2](../sys-svc-proxy/templates/vhost/ws_generic.conf.j2); the default server sets `-`), and the access log format of [nginx.conf.j2](../sys-svc-webserver-core/templates/nginx.conf.j2) ends with it, so every access line names the app of its vhost. [files/wazuh/rules.xml](./files/wazuh/rules.xml) raises `101301` for a 5xx answer (OWASP A10) and `101303` for thirty denied (401/403) requests within a minute from one address (OWASP A01), naming the app.
