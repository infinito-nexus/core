# covers: ansible.cfg meta/distros.yml plugins/filter/** plugins/lookup/registry_vendors.py utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/hosts.py utils/cache/records.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/dependency_resolver.py utils/roles/lifecycle.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py
"""Unit tests for the ``volume`` lookup plugin.

Pins the SPOT contract that replaces the legacy

    {{ (applications | get_app_conf(application_id, 'docker.volumes', True))[name] }}

ad-hoc list-walk: callers always get a normalised dict with both the
effective docker volume name and the original semantic name, plus the
legacy ``path:`` field surfaced for path-style entries.
"""

from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from plugins.lookup.volume import LookupModule


def _run(
    application_id: str,
    name: str,
    *,
    canonical: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    with (
        patch(
            "plugins.lookup.volume.get_canonical_volumes",
            return_value=canonical if canonical is not None else {},
        ),
        patch("plugins.lookup.volume.get_application_defaults"),
    ):
        return LookupModule().run([application_id, name], variables={})


class TestVolumeLookup(unittest.TestCase):
    def test_returns_docker_name_when_present(self):
        canonical = {
            "data": {
                "type": "volume",
                "name": "mattermost_data",
                "mounts": [
                    {"service": "application", "target": "/mattermost/data"},
                ],
            },
        }
        out = _run("web-app-mattermost", "data", canonical=canonical)
        self.assertEqual(len(out), 1)
        entry = out[0]
        self.assertEqual(entry["name"], "mattermost_data")
        self.assertEqual(entry["semantic_name"], "data")
        self.assertEqual(entry["docker_name"], "mattermost_data")
        self.assertEqual(entry["type"], "volume")
        self.assertEqual(entry["path"], "")
        self.assertEqual(entry["source"], "")
        self.assertIsNone(entry["nfs"])
        self.assertNotIn("uid", entry)
        self.assertNotIn("gid", entry)
        self.assertEqual(
            entry["mounts"],
            [{"service": "application", "target": "/mattermost/data"}],
        )

    def test_falls_back_to_semantic_name_when_docker_name_missing(self):
        canonical = {
            "config": {
                "type": "bind",
                "source": "/etc/listmonk/config.toml",
            },
        }
        out = _run("web-app-listmonk", "config", canonical=canonical)
        entry = out[0]
        self.assertEqual(entry["name"], "config")
        self.assertEqual(entry["semantic_name"], "config")
        self.assertEqual(entry["docker_name"], "")
        self.assertEqual(entry["type"], "bind")
        self.assertEqual(entry["source"], "/etc/listmonk/config.toml")

    def test_returns_path_from_path_entries(self):
        canonical = {
            "www": {"type": "volume", "path": "/var/www/"},
            "nginx": {"type": "volume", "path": "/etc/nginx/"},
        }
        out = _run("svc-prx-openresty", "www", canonical=canonical)
        entry = out[0]
        self.assertEqual(entry["semantic_name"], "www")
        self.assertEqual(entry["name"], "www")
        self.assertEqual(entry["path"], "/var/www/")
        self.assertEqual(entry["type"], "volume")

    def test_returns_full_dict_for_various_types(self):
        canonical = {
            "nginx_conf": {
                "type": "config",
                "source": "/etc/nginx/nginx.conf",
                "mounts": [
                    {
                        "service": "openresty",
                        "target": "/usr/local/openresty/nginx/conf/nginx.conf",
                    },
                ],
            },
            "docker_sock": {
                "type": "bind",
                "source": "/var/run/docker.sock",
                "mounts": [
                    {"service": "openresty", "target": "/var/run/docker.sock"},
                ],
            },
            "tls_key": {
                "type": "secret",
                "source": "/run/secrets/tls.key",
            },
            "scratch": {
                "type": "tmpfs",
                "mounts": [{"service": "application", "target": "/tmp"}],
            },
            "shared": {
                "type": "volume",
                "name": "mediawiki_shared",
                "nfs": True,
            },
        }

        config = _run("svc-prx-openresty", "nginx_conf", canonical=canonical)[0]
        self.assertEqual(config["type"], "config")
        self.assertEqual(config["source"], "/etc/nginx/nginx.conf")
        self.assertEqual(len(config["mounts"]), 1)

        bind = _run("svc-prx-openresty", "docker_sock", canonical=canonical)[0]
        self.assertEqual(bind["type"], "bind")
        self.assertEqual(bind["source"], "/var/run/docker.sock")

        secret = _run("svc-prx-openresty", "tls_key", canonical=canonical)[0]
        self.assertEqual(secret["type"], "secret")
        self.assertEqual(secret["source"], "/run/secrets/tls.key")
        self.assertEqual(secret["mounts"], [])

        tmpfs = _run("svc-prx-openresty", "scratch", canonical=canonical)[0]
        self.assertEqual(tmpfs["type"], "tmpfs")
        self.assertEqual(tmpfs["source"], "")

        shared = _run("web-app-mediawiki", "shared", canonical=canonical)[0]
        self.assertEqual(shared["name"], "mediawiki_shared")
        self.assertEqual(shared["semantic_name"], "shared")
        self.assertIs(shared["nfs"], True)

    def test_owner_is_returned_only_when_declared(self):
        canonical = {
            "token": {
                "type": "secret",
                "source": "/x/token",
                "uid": 64101,
                "gid": 64102,
            },
            "plain": {"type": "secret", "source": "/x/plain"},
        }
        token = _run("web-app-semaphore", "token", canonical=canonical)[0]
        self.assertEqual((token["uid"], token["gid"]), (64101, 64102))
        plain = _run("web-app-semaphore", "plain", canonical=canonical)[0]
        self.assertNotIn("uid", plain)
        self.assertNotIn("gid", plain)

    def test_raises_when_name_not_found(self):
        canonical = {
            "data": {"type": "volume", "name": "mattermost_data"},
        }
        with self.assertRaises(AnsibleError):
            _run("web-app-mattermost", "missing", canonical=canonical)

    def test_raises_when_role_has_no_canonical_meta(self):
        with self.assertRaises(AnsibleError):
            _run("web-app-no-such-role", "data", canonical={})

    def test_missing_terms_raise(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run([], variables={})
        with self.assertRaises(AnsibleError):
            LookupModule().run(["web-app-mattermost", "data", "extra"], variables={})

    def test_one_term_returns_full_canonical_dict(self):
        canonical = {
            "data": {"type": "volume", "name": "mm_data"},
            "config": {"type": "bind", "source": "/etc/foo"},
        }
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes",
                return_value=canonical,
            ),
            patch("plugins.lookup.volume.get_application_defaults"),
        ):
            result = LookupModule().run(["web-app-mattermost"], variables={})
        self.assertEqual(result, [canonical])

    def test_one_term_returns_empty_dict_when_no_meta(self):
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes",
                return_value={},
            ),
            patch("plugins.lookup.volume.get_application_defaults"),
        ):
            result = LookupModule().run(["web-app-no-meta"], variables={})
        self.assertEqual(result, [{}])

    def test_empty_application_id_raises(self):
        with self.assertRaises(AnsibleError):
            _run("", "data", canonical={"data": {}})

    def test_empty_name_raises(self):
        with self.assertRaises(AnsibleError):
            _run("web-app-mattermost", "", canonical={"data": {}})

    def test_forces_defaults_build_on_registry_miss(self):
        populated = {"data": {"type": "volume"}}
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes",
                side_effect=[{}, populated],
            ) as gcv,
            patch(
                "plugins.lookup.volume.get_application_defaults",
            ) as gad,
        ):
            result = LookupModule().run(["svc-ai-ollama"], variables={})
        self.assertEqual(result, [populated])
        gad.assert_called_once()
        self.assertEqual(gcv.call_count, 2)

    def test_populated_registry_skips_build(self):
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes",
                return_value={"data": {"type": "volume"}},
            ),
            patch(
                "plugins.lookup.volume.get_application_defaults",
            ) as gad,
        ):
            LookupModule().run(["web-app-mattermost"], variables={})
        gad.assert_not_called()

    def _field(self, entry: dict[str, Any], field: str) -> list[Any]:
        variables = {"dir": "/srv"}
        lookup = LookupModule(templar=Templar(loader=DataLoader(), variables=variables))
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes",
                return_value={"cfg": entry},
            ),
            patch("plugins.lookup.volume.get_application_defaults"),
        ):
            return lookup.run(["svc-db-redis", "cfg"], variables=variables, field=field)

    def test_source_field_returns_the_rendered_source(self):
        entry = {"type": "secret", "source": "{{ dir }}/infinito.conf"}
        self.assertEqual(self._field(entry, "source"), ["/srv/infinito.conf"])

    def test_source_field_of_an_entry_without_source_raises(self):
        with self.assertRaises(AnsibleError):
            self._field({"type": "volume"}, "source")

    def test_an_unrendered_source_raises(self):
        with self.assertRaises(AnsibleError):
            self._field({"type": "secret", "source": "{{ other }}/x"}, "source")

    def test_unknown_field_raises(self):
        with self.assertRaises(AnsibleError):
            self._field({"type": "secret", "source": "/x"}, "mounts")


class TestBindSourceRendering(unittest.TestCase):
    def _source(self, source: str, variables: dict[str, Any]) -> str:
        canonical = {
            "mirror": {
                "type": "bind",
                "source": source,
                "mounts": [{"service": "cache", "target": "/docker_mirror_cache"}],
            }
        }
        lookup = LookupModule(templar=Templar(loader=DataLoader(), variables=variables))
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes", return_value=canonical
            ),
            patch("plugins.lookup.volume.get_application_defaults"),
        ):
            return lookup.run(["svc-registry-cache", "mirror"], variables=variables)[0][
                "source"
            ]

    def test_a_templated_source_is_rendered_in_the_callers_context(self):
        self.assertEqual(
            self._source("{{ [base, 'mirror'] | path_join }}", {"base": "/srv/cache"}),
            "/srv/cache/mirror",
        )

    def test_a_plain_source_is_returned_as_declared(self):
        self.assertEqual(self._source("/srv/cache/mirror", {}), "/srv/cache/mirror")

    def test_an_unrenderable_source_fails_naming_the_entry(self):
        with self.assertRaisesRegex(AnsibleError, "'mirror' of 'svc-registry-cache'"):
            self._source("{{ undefined_base }}/mirror", {})


class TestOwnerRendering(unittest.TestCase):
    def _owner(self, uid: Any, variables: dict[str, Any]) -> dict[str, Any]:
        canonical = {
            "token": {
                "type": "secret",
                "source": "/srv/token",
                "uid": uid,
                "gid": uid,
                "mounts": [{"service": "runner", "target": "/run/secrets/token"}],
            }
        }
        lookup = LookupModule(templar=Templar(loader=DataLoader(), variables=variables))
        with (
            patch(
                "plugins.lookup.volume.get_canonical_volumes", return_value=canonical
            ),
            patch("plugins.lookup.volume.get_application_defaults"),
        ):
            resolved = lookup.run(["web-app-semaphore", "token"], variables=variables)
        return {key: resolved[0][key] for key in ("uid", "gid")}

    def test_a_templated_owner_is_rendered_to_an_integer(self):
        self.assertEqual(
            self._owner("{{ runner.uid }}", {"runner": {"uid": 64101}}),
            {"uid": 64101, "gid": 64101},
        )

    def test_a_written_out_owner_is_returned_as_declared(self):
        self.assertEqual(self._owner(1000, {}), {"uid": 1000, "gid": 1000})

    def test_an_unrenderable_owner_fails_naming_the_field(self):
        with self.assertRaisesRegex(AnsibleError, "uid of 'token'"):
            self._owner("{{ undefined_runner.uid }}", {})


if __name__ == "__main__":
    unittest.main()
