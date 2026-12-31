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
| `svc-ai-agent-broker` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-agent-orchestrator` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-agent-provisioner` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-freellmapi` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-ai-jupyter` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-libretranslate-engine` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-litellm` | `2` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-ai-lmstudio` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-ltengine` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-mcp-adapter` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-models` | `none` | `none` | none |
| `svc-ai-nllb-engine` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-ollama` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-robot` | `none` | `none` | none |
| `svc-ai-s1` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-searxng` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-speech` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-ai-tika` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-bkp-local-2-device` | `0` | `unit:svc-bkp-local-2-device` | none |
| `svc-bkp-nfs-2-local` | `0` | `unit:svc-bkp-nfs-2-local` | none |
| `svc-bkp-remote-2-local` | `0` | `unit:svc-bkp-remote-2-local` | none |
| `svc-bkp-secrets-2-local` | `0` | `unit:svc-bkp-secrets-2-local` | none |
| `svc-bkp-volume-2-local` | `0` | `unit:svc-bkp-volume-2-local` | none |
| `svc-cache-package` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-elasticsearch` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-mariadb` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-memcached` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-db-openldap` | `2` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-postgres` | `2` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-qdrant` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-db-rabbitmq` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-redis` | `1` | `stdout` | wrong password, shell in the container, known vulnerability |
| `svc-db-typesense` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-dns-knot` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-dns-unbound` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-net-firewall` | `0` | `unit:nftables.service` | none |
| `svc-net-keepalived` | `0` | `unit:keepalived.service` | none |
| `svc-net-tor` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-net-tor-smtp` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-net-wireguard` | `none` | `none` | none |
| `svc-opt-keyboard-color` | `0` | `unit:svc-opt-keyboard-color` | none |
| `svc-opt-ssd-hdd` | `0` | `unit:svc-opt-ssd-hdd` | none |
| `svc-opt-swapfile` | `none` | `none` | none |
| `svc-prx-openresty` | `2` | `stdout` | attack request, shell in the container, known vulnerability |
| `svc-registry-cache` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-registry-docker` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-runner` | `1` | `stdout` | shell in the container, known vulnerability |
| `svc-stack` | `none` | `none` | none |
| `svc-storage-nfs-client` | `none` | `none` | none |
| `svc-storage-nfs-server` | `0` | `unit:nfs-ganesha.service` (ganesha), `unit:nfs-server.service` (kernel) | none |
| `svc-swarm-manager` | `none` | `none` | none |
| `svc-swarm-node` | `0` | `unit:docker.service` | none |
| `svc-virt-incus` | `0` | `unit:incus.service` | none |
| `svc-virt-kata` | `none` | `none` | none |
| `svc-virt-showroom` | `1` | `proxy` | attack request |
| `web-app-agent-fixture` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-akaunting` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-atmo` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-baserow` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-bigbluebutton` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-bluesky` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-bookwyrm` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-bridgy-fed` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-checkmk` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-chess` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-confluence` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-dashboard` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-decidim` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-discourse` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-docs` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-email` | `none` | `none` | none |
| `web-app-erpnext` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-espocrm` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-fediwall` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-fider` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-flowise` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-friendica` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-funkwhale` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-fusiondirectory` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-gitea` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-gitlab` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-grafana` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-hermes` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-homeassistant` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-hugo` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-jellyfin` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-jenkins` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-jira` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-jitsi` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-joomla` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-keycloak` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-kix` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-lam` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-listmonk` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-litellm` | `1` | `proxy` | attack request, wrong password |
| `web-app-littlejs` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-magento` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-mailu` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-map-animator` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-mastodon` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-matomo` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-matrix` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-mattermost` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-mediawiki` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-meta` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-mini-qr` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-mobilizon` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-moodle` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-n8n` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-navigator` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-nextcloud` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-nod` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-odoo` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-openbao` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-openclaw` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-opencloud` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-openpost` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-openproject` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-opentalk` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-openwebui` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-peertube` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-penpot` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-pgadmin` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-phpldapadmin` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-phpmyadmin` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-pihole` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-pixelfed` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-postmarks` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-presenton` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-pretix` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-prometheus` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-proxmox` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-romm` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-roulette-wheel` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-app-seaweedfs` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-semaphore` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-shopware` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-snipe-it` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-socialhome` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-stalwart` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-suitecrm` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-taiga` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-wazuh` | `none` | `none` | none |
| `web-app-weblate` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-wordpress` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-workspace` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-worldmonitor` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-xwiki` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-yourls` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-app-zammad` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-opt-rdr-domains` | `1` | `proxy` | attack request |
| `web-opt-rdr-www` | `none` | `none` | none |
| `web-svc-access-request` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-svc-api` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-asset` | `1` | `proxy` | attack request |
| `web-svc-assistant` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-cdn` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-collabora` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-coturn` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-design` | `1` | `proxy` | attack request |
| `web-svc-file` | `1` | `proxy` | attack request |
| `web-svc-html` | `1` | `proxy` | attack request |
| `web-svc-legal` | `none` | `none` | none |
| `web-svc-libretranslate` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-svc-logout` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-loki` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-menu` | `1` | `proxy` | attack request |
| `web-svc-mirror` | `1` | `proxy` | attack request |
| `web-svc-onlyoffice` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-s1` | `1` | `proxy` | attack request |
| `web-svc-seaweedfs` | `2` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |
| `web-svc-simpleicons` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-translate` | `1` | `stdout` | attack request, shell in the container, known vulnerability |
| `web-svc-xmpp` | `1` | `stdout` | attack request, wrong password, shell in the container, known vulnerability |

<!-- monitoring-table:end -->
