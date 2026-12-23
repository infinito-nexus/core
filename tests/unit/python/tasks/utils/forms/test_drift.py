# covers: ansible.cfg group_vars/all/22_logging.yml meta/distros.yml plugins/__init__.py plugins/filter/** plugins/lookup/__init__.py plugins/lookup/registry_vendors.py roles/sys-svc-log-collector/templates/collector.alloy.j2 roles/sys-svc-log-collector/vars/main.yml roles/web-svc-loki/meta/services.yml roles/web-svc-loki/templates/rules.yaml.j2 roles/web-svc-loki/vars/main.yml tasks/utils/forms/drift.yml tasks/utils/forms/drift_report.yml tests/unit/python/roles/__init__.py roles/sys-svc-log-collector/tests/unit/python/__init__.py roles/sys-svc-log-collector/tests/unit/python/templates/__init__.py roles/sys-svc-log-collector/tests/unit/python/templates/test_collector_alloy.py roles/web-svc-loki/tests/unit/python/__init__.py roles/web-svc-loki/tests/unit/python/test_loki_rules.py utils/agents/__init__.py utils/agents/budget.py utils/agents/vm_template.py utils/agents/workspace.py utils/cache/artefact_urls.py utils/cache/artefacts.py utils/cache/base.py utils/cache/carrier.py utils/cache/hosts.py utils/cache/records.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/csp/__init__.py utils/csp/tokens.py utils/csp/vhost_hashes.py utils/digests.py utils/distros.py utils/docker/__init__.py utils/docker/image/__init__.py utils/docker/image/architecture_tags.py utils/docker/image/custom.py utils/docker/image/pin.py utils/docker/image/ref.py utils/docker/image/toolchain.py utils/docker/paths_utils.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/domains/list.py utils/domains/primary_domain.py utils/domains/unserved.py utils/env/__init__.py utils/env/context.py utils/env/handlers/__init__.py utils/env/handlers/act_platform_image.py utils/env/handlers/docker_platform.py utils/env/handlers/gha_passthrough.py utils/env/handlers/github_repository_owner.py utils/env/handlers/infinito/__init__.py utils/env/handlers/infinito/build.py utils/env/handlers/infinito/ca/__init__.py utils/env/handlers/infinito/ca/bundle_candidates.py utils/env/handlers/infinito/ca/cert_host.py utils/env/handlers/infinito/cache/__init__.py utils/env/handlers/infinito/cache/artefact_base.py utils/env/handlers/infinito/cache/host/__init__.py utils/env/handlers/infinito/cache/host/pacman_path.py utils/env/handlers/infinito/cache/host/sync.py utils/env/handlers/infinito/cache/hosts.py utils/env/handlers/infinito/cache/http_hosts.py utils/env/handlers/infinito/cache/paths.py utils/env/handlers/infinito/cache/pin.py utils/env/handlers/infinito/cache/registries.py utils/env/handlers/infinito/cache/stack.py utils/env/handlers/infinito/cache/tls.py utils/env/handlers/infinito/cache/upstreams.py utils/env/handlers/infinito/container.py utils/env/handlers/infinito/dir/__init__.py utils/env/handlers/infinito/dir/backups.py utils/env/handlers/infinito/dir/secrets.py utils/env/handlers/infinito/dir/var_lib.py utils/env/handlers/infinito/distro.py utils/env/handlers/infinito/distros.py utils/env/handlers/infinito/docker/__init__.py utils/env/handlers/infinito/docker/embedded_dns.py utils/env/handlers/infinito/docker/volume.py utils/env/handlers/infinito/domain.py utils/env/handlers/infinito/fork/__init__.py utils/env/handlers/infinito/fork/account.py utils/env/handlers/infinito/fork/repository_url.py utils/env/handlers/infinito/ghcr_mirror.py utils/env/handlers/infinito/git_identity.py utils/env/handlers/infinito/gpu/__init__.py utils/env/handlers/infinito/gpu/count.py utils/env/handlers/infinito/gpu/only_tests.py utils/env/handlers/infinito/i18n/__init__.py utils/env/handlers/infinito/i18n/tuning.py utils/env/handlers/infinito/image.py utils/env/handlers/infinito/image_repository.py utils/env/handlers/infinito/infra.py utils/env/handlers/infinito/inventory.py utils/env/handlers/infinito/ip_range.py utils/env/handlers/infinito/is_wsl2.py utils/env/handlers/infinito/lifecycles.py utils/env/handlers/infinito/lint_runner.py utils/env/handlers/infinito/memory.py utils/env/handlers/infinito/outer_network_mtu.py utils/env/handlers/infinito/package_cache/__init__.py utils/env/handlers/infinito/package_cache/admin_password.py utils/env/handlers/infinito/package_cache/direct_mem.py utils/env/handlers/infinito/package_cache/heap.py utils/env/handlers/infinito/package_cache/url.py utils/env/handlers/infinito/parent_image.py utils/env/handlers/infinito/playwright/__init__.py utils/env/handlers/infinito/playwright/reports_base_dir.py utils/env/handlers/infinito/playwright/stage_base_dir.py utils/env/handlers/infinito/pull_policy.py utils/env/handlers/infinito/rescue/__init__.py utils/env/handlers/infinito/rescue/diagnostics_dir.py utils/env/handlers/infinito/rescue/dns53_sampler_log.py utils/env/handlers/infinito/rescue/local_dumps_dir.py utils/env/handlers/infinito/running_on/__init__.py utils/env/handlers/infinito/running_on/act.py utils/env/handlers/infinito/running_on/github.py utils/env/handlers/infinito/swarm_nfs/__init__.py utils/env/handlers/infinito/swarm_nfs/export_base.py utils/env/handlers/infinito/swarm_nfs/state_path.py utils/env/handlers/infinito/target_ip.py utils/env/handlers/infinito/tools/__init__.py utils/env/handlers/infinito/tools/idle.py utils/env/handlers/infinito/tools/libretranslate.py utils/env/handlers/infinito/tools/litellm.py utils/env/handlers/infinito/tools/models.py utils/env/handlers/infinito/tools/s1.py utils/env/handlers/infinito/tools/translate.py utils/env/handlers/infinito/tor_socks_port.py utils/env/handlers/infinito/worker/__init__.py utils/env/handlers/infinito/worker/cpu.py utils/env/handlers/infinito/worker/fetch.py utils/env/handlers/nix_config.py utils/env/handlers/passthrough.py utils/env/parser.py utils/env/runtime.py utils/get_url.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/i18n/__init__.py utils/i18n/limits.py utils/kcadm_json.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/networks/__init__.py utils/networks/address.py utils/networks/infra.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/paths.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/form_schema.py utils/roles/applications/forms.py utils/roles/applications/mounts.py utils/roles/applications/security_headers.py utils/roles/applications/services/__init__.py utils/roles/applications/services/cpus.py utils/roles/applications/services/preload.py utils/roles/applications/services/registry.py utils/roles/applications/source_kinds.py utils/roles/applications/status_codes.py utils/roles/categories.py utils/roles/dependency_resolver.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/lifecycle.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/roles/rbac/__init__.py utils/roles/rbac/catalogue.py utils/roles/rbac/scoped.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/runner/__init__.py utils/runner/semaphore.py utils/runner/store.py utils/security/__init__.py utils/security/engine.py utils/sizes.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/vars.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/update/__init__.py utils/update/base.py utils/update_check/__init__.py utils/update_check/common.py utils/update_check/network.py utils/update_check/storage.py utils/yaml_bootstrap.py
from __future__ import annotations

import importlib
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

collector = importlib.import_module(
    "roles.sys-svc-log-collector.tests.unit.python.templates.test_collector_alloy"
)
loki = importlib.import_module("roles.web-svc-loki.tests.unit.python.test_loki_rules")

TASKS = PROJECT_ROOT / "tasks/utils/forms/drift.yml"
REPORT = PROJECT_ROOT / "tasks/utils/forms/drift_report.yml"
LOGGING = PROJECT_ROOT / "group_vars/all/22_logging.yml"
COLLECTOR = PROJECT_ROOT / "roles/sys-svc-log-collector/templates/collector.alloy.j2"
APPLICATION = "web-app-demo"
LINE = f"{APPLICATION}: general.relay (services.mail.relay): 'old' -> 'new'"
STREAM = re.compile(r"count_over_time\(\{(?P<matchers>[^}]*)\}")
MATCHER = re.compile(r'(?P<label>\w+)="(?P<value>[^"]*)"')
GROUPING = re.compile(r"^sum by \((?P<labels>[^)]*)\)")


def _tasks(path=TASKS) -> list[dict]:
    return load_yaml_any(str(path), default_if_missing=[])


def _render(expression: str, **variables):
    logging = DataLoader().load_from_file(str(LOGGING), trusted_as_template=True)
    templar = Templar(loader=DataLoader(), variables={**logging, **variables})
    return templar.template(_trust_as_template(expression))


def _event_labels() -> dict[str, str]:
    """
    Returns:
        The ``__journal_<field>`` labels Alloy's journal source reads from the
        event the drift report raises.
    """
    stdin = _tasks(REPORT)[1]["ansible.builtin.command"]["stdin"]
    rendered = _render(stdin, item=LINE, application_id=APPLICATION)
    return {
        f"__journal_{field.lower()}": value
        for field, _, value in (line.partition("=") for line in rendered.splitlines())
    }


def _collected(source: str | None = None) -> dict | None:
    """
    Args:
        source: the collector template, the role's own when None.

    Returns:
        The labels the rendered collector pipeline gives the drift event, None
        when a drop rule discards it.
    """
    rules = collector._rules(collector._render(source))
    return collector._relabel(rules, _event_labels())


def _drift_query() -> tuple[dict[str, str], list[str]]:
    """
    Returns:
        The stream matchers and the grouping labels of the rendered Loki drift
        rule.
    """
    expr = loki._rules()[loki.VARS["LOKI_DRIFT_RULE_NAME"]]["expr"]
    matchers = STREAM.search(expr).group("matchers")
    grouping = GROUPING.match(expr).group("labels")
    return (
        {
            match.group("label"): match.group("value")
            for match in MATCHER.finditer(matchers)
        },
        [label.strip() for label in grouping.split(",")],
    )


def _unread(labels: dict | None) -> list[str]:
    """
    Args:
        labels: the labels the collector gives the drift event, None when it
            drops the event.

    Returns:
        Each matcher and grouping label of the Loki drift rule the event lacks.
    """
    matchers, grouping = _drift_query()
    held = labels or {}
    return [
        *(
            f"{label}={value}"
            for label, value in matchers.items()
            if held.get(label) != value
        ),
        *(label for label in grouping if not held.get(label)),
    ]


class TestDriftReport(unittest.TestCase):
    def test_the_lines_come_from_the_drift_lookup(self):
        self.assertEqual(
            _tasks()[0]["ansible.builtin.set_fact"]["forms_drift_lines"],
            "{{ lookup('form_drift', application_id, forms_drift_current) }}",
        )

    def test_the_lines_go_to_the_shared_report(self):
        self.assertEqual(
            _tasks()[1]["ansible.builtin.include_tasks"],
            "{{ lookup('path_absolute', 'tasks/utils/forms/drift_report.yml') }}",
        )

    def test_the_event_carries_the_line_the_identifier_and_the_application(self):
        stdin = _tasks(REPORT)[1]["ansible.builtin.command"]["stdin"]
        rendered = _render(stdin, item=LINE, application_id=APPLICATION)
        self.assertEqual(
            [
                f"MESSAGE={LINE}",
                "SYSLOG_IDENTIFIER=infinito-forms-drift",
                "PRIORITY=4",
                f"INFINITO_APPLICATION={APPLICATION}",
            ],
            rendered.splitlines(),
        )

    def test_the_collector_gives_the_event_every_label_the_rule_reads(self):
        labels = _collected()
        self.assertNotEqual(_drift_query()[0], {})
        self.assertEqual(_unread(labels), [])
        self.assertEqual(labels["application"], APPLICATION)

    def test_negative_control_a_collector_without_a_label_fails_the_rule(self):
        source = read_text(str(COLLECTOR))
        for label in ("identifier", "application"):
            with self.subTest(label=label):
                renamed = source.replace(
                    f'target_label  = "{label}"', f'target_label  = "{label}_x"'
                )
                self.assertNotEqual(source, renamed)
                self.assertNotEqual(_unread(_collected(renamed)), [])


if __name__ == "__main__":
    unittest.main()
