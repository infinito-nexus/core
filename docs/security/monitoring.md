# Monitoring Coverage 🔭

This page shows how far Wazuh, which watches a deployment for attacks, is meant to watch each `web-*` and `svc-*` role of this repository.
The tier is the target the role declares in its `meta/services.yml`, not a measured result.
[layout.md](../contributing/design/role/services/layout.md#security-monitoring-monitoring-) explains the tiers and the logs.

A probe is a staged event that Wazuh has to notice, for example a known attack request.
A probe in this table says nothing about a weakness of the role.

An `open` role does not declare its target yet.
Its row lists the probes its files already show, and leaves out whether the role has a sign-in.

Roles pulled from another repository are not listed.
You MUST NOT edit the table by hand.
Run `make monitoring-table` after you change a role.

<!-- monitoring-table:begin -->

| Role | Target tier | Log | Probes that apply |
|---|---|---|---|
| `svc-ai-agent-broker` | open | open | shell in the container, known vulnerability |
| `svc-ai-agent-orchestrator` | open | open | shell in the container, known vulnerability |
| `svc-ai-agent-provisioner` | open | open | shell in the container, known vulnerability |
| `svc-ai-freellmapi` | open | open | shell in the container, known vulnerability |
| `svc-ai-jupyter` | open | open | shell in the container, known vulnerability |
| `svc-ai-libretranslate-engine` | open | open | shell in the container, known vulnerability |
| `svc-ai-litellm` | open | open | shell in the container, known vulnerability |
| `svc-ai-lmstudio` | open | open | shell in the container, known vulnerability |
| `svc-ai-ltengine` | open | open | shell in the container, known vulnerability |
| `svc-ai-mcp-adapter` | open | open | shell in the container, known vulnerability |
| `svc-ai-models` | open | open | none |
| `svc-ai-nllb-engine` | open | open | shell in the container, known vulnerability |
| `svc-ai-ollama` | open | open | shell in the container, known vulnerability |
| `svc-ai-robot` | open | open | none |
| `svc-ai-s1` | open | open | shell in the container, known vulnerability |
| `svc-ai-searxng` | open | open | shell in the container, known vulnerability |
| `svc-ai-speech` | open | open | shell in the container, known vulnerability |
| `svc-ai-tika` | open | open | shell in the container, known vulnerability |
| `svc-bkp-local-2-device` | open | open | none |
| `svc-bkp-nfs-2-local` | open | open | none |
| `svc-bkp-remote-2-local` | open | open | none |
| `svc-bkp-secrets-2-local` | open | open | none |
| `svc-bkp-volume-2-local` | open | open | none |
| `svc-cache-package` | open | open | shell in the container, known vulnerability |
| `svc-db-elasticsearch` | open | open | shell in the container, known vulnerability |
| `svc-db-mariadb` | open | open | shell in the container, known vulnerability |
| `svc-db-memcached` | open | open | shell in the container, known vulnerability |
| `svc-db-openldap` | open | open | shell in the container, known vulnerability |
| `svc-db-postgres` | open | open | shell in the container, known vulnerability |
| `svc-db-qdrant` | open | open | shell in the container, known vulnerability |
| `svc-db-rabbitmq` | open | open | shell in the container, known vulnerability |
| `svc-db-redis` | open | open | shell in the container, known vulnerability |
| `svc-db-typesense` | open | open | shell in the container, known vulnerability |
| `svc-dns-knot` | open | open | shell in the container, known vulnerability |
| `svc-dns-unbound` | open | open | shell in the container, known vulnerability |
| `svc-net-firewall` | open | open | none |
| `svc-net-keepalived` | `0` | `unit:keepalived.service` | none |
| `svc-net-tor` | open | open | shell in the container, known vulnerability |
| `svc-net-tor-smtp` | open | open | shell in the container, known vulnerability |
| `svc-net-wireguard` | open | open | none |
| `svc-opt-keyboard-color` | open | open | none |
| `svc-opt-ssd-hdd` | open | open | none |
| `svc-opt-swapfile` | open | open | none |
| `svc-prx-openresty` | open | open | attack request, shell in the container, known vulnerability |
| `svc-registry-cache` | open | open | shell in the container, known vulnerability |
| `svc-registry-docker` | open | open | shell in the container, known vulnerability |
| `svc-runner` | open | open | shell in the container, known vulnerability |
| `svc-stack` | open | open | none |
| `svc-storage-nfs-client` | open | open | none |
| `svc-storage-nfs-server` | open | open | none |
| `svc-swarm-manager` | open | open | none |
| `svc-swarm-node` | open | open | none |
| `svc-virt-incus` | open | open | none |
| `svc-virt-kata` | open | open | none |
| `svc-virt-showroom` | open | open | attack request |
| `web-app-agent-fixture` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-akaunting` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-atmo` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-baserow` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-bigbluebutton` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-bluesky` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-bookwyrm` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-bridgy-fed` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-checkmk` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-chess` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-confluence` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-dashboard` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-decidim` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-discourse` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-docs` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-email` | open | open | none |
| `web-app-erpnext` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-espocrm` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-fediwall` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-fider` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-flowise` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-friendica` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-funkwhale` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-fusiondirectory` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-gitea` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-gitlab` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-grafana` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-hermes` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-homeassistant` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-hugo` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-jellyfin` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-jenkins` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-jira` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-jitsi` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-joomla` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-keycloak` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-kix` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-lam` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-listmonk` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-litellm` | open | open | attack request |
| `web-app-littlejs` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-magento` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mailu` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-map-animator` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mastodon` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-matomo` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-matrix` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mattermost` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mediawiki` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-meta` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mini-qr` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-mobilizon` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-moodle` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-n8n` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-navigator` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-nextcloud` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-nod` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-odoo` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-openbao` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-openclaw` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-opencloud` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-openpost` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-openproject` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-opentalk` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-openwebui` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-peertube` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-penpot` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-pgadmin` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-phpldapadmin` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-phpmyadmin` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-pihole` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-pixelfed` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-postmarks` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-presenton` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-pretix` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-prometheus` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-proxmox` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-romm` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-roulette-wheel` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-seaweedfs` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-semaphore` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-shopware` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-snipe-it` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-socialhome` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-stalwart` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-suitecrm` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-taiga` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-wazuh` | `none` | `none` | none |
| `web-app-weblate` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-wordpress` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-workspace` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-worldmonitor` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-xwiki` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-yourls` | open | open | attack request, shell in the container, known vulnerability |
| `web-app-zammad` | open | open | attack request, shell in the container, known vulnerability |
| `web-opt-rdr-domains` | open | open | none |
| `web-opt-rdr-www` | open | open | none |
| `web-svc-access-request` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-api` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-asset` | open | open | none |
| `web-svc-assistant` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-cdn` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-collabora` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-coturn` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-design` | open | open | none |
| `web-svc-file` | open | open | attack request |
| `web-svc-html` | open | open | attack request |
| `web-svc-legal` | open | open | none |
| `web-svc-libretranslate` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-logout` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-loki` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-menu` | `none` | `none` | none |
| `web-svc-mirror` | open | open | attack request |
| `web-svc-onlyoffice` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-s1` | open | open | attack request |
| `web-svc-seaweedfs` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-simpleicons` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-translate` | open | open | attack request, shell in the container, known vulnerability |
| `web-svc-xmpp` | open | open | attack request, shell in the container, known vulnerability |

<!-- monitoring-table:end -->
