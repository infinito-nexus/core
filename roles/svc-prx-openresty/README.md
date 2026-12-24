# OpenResty

This role deploys OpenResty with Docker Compose, Swarm or Kubernetes, validates its configuration, and restarts it on changes.

## Description

- Runs an OpenResty container in host network mode under Compose  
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
- **One copy per server under Kubernetes:** Changed files are rolled out one server after the other. The mode stays refused until the role sets `modes.kubernetes.enabled`, which waits for its first green run in CI.

## Further Reading

- [OpenResty Docker Hub](https://hub.docker.com/r/openresty/openresty)  
- [OpenResty Official Documentation](https://openresty.org/)  
- [Ansible Docker Compose Role on Galaxy](https://galaxy.ansible.com/)  
