# OpenResty

This role deploys OpenResty with Docker Compose or Swarm, validates its configuration, and restarts it on changes.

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

## Renewed certificates under Kubernetes

The role [sys-ctl-mtn-cert-renew](../sys-ctl-mtn-cert-renew/) brings a renewed certificate to the pods. It reads its settings here, under `services.openresty.cert_renew`:

| Key | Meaning |
|---|---|
| `kubectl` | The kubectl of the host that renews. |
| `kubeconfig` | The access file for `kubectl`. Empty lets `kubectl` find its own: the one of k3s, or the one of [svc-k8s-api](../svc-k8s-api/). |
| `account` | The account the renewal acts as, with the rights of [account.yml.j2](../sys-ctl-mtn-cert-renew/templates/account.yml.j2). Empty in a customer's cluster, where the deploy account may not grant rights and reaches the namespace itself. |
| `rollout_seconds` | How long the pods of all servers may take. After that the old certificate returns. |

A pod of the proxy still answers for ten seconds after its end began. Until then a server may send visitors to it, although the new pod is ready.

## Features

- **Automated provisioning:** Configured by Ansible without manual steps.
- **One copy per server under Kubernetes:** Changed files are rolled out one server after the other. The mode stays refused until the role sets `modes.kubernetes.enabled`, which waits for its first green run in CI.

## Further Reading

- [OpenResty Docker Hub](https://hub.docker.com/r/openresty/openresty)  
- [OpenResty Official Documentation](https://openresty.org/)  
- [Ansible Docker Compose Role on Galaxy](https://galaxy.ansible.com/)  
