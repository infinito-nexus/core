import re
import unittest
from typing import ClassVar

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from plugins.lookup.container_logging import LOG_LABEL, render_logging
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT


class TestDockerComposeTemplates(unittest.TestCase):
    TEMPLATE_PATTERN = f"roles/*/{ROLE_FILE_TEMPL_COMPOSE}"

    ALLOWED_BEFORE_BASE: ClassVar[list[re.Pattern]] = [
        re.compile(r"^\s*$"),
        re.compile(r"^\s*version:.*$"),
        re.compile(r"^\s*#.*$"),
        re.compile(r"^\s*\{\#.*\#\}\s*$"),
    ]

    BASE_INCLUDE = "{% include 'roles/sys-svc-compose/templates/base.yml.j2' %}"
    NET_INCLUDE = "{{ lookup('compose_networks') }}"
    NET_INCLUDE_RE: ClassVar[re.Pattern] = re.compile(
        r"\{\{\s*lookup\(\s*'compose_networks'[^)]*\)\s*\}\}"
    )
    HOST_MODE = 'network_mode: "host"'

    def test_docker_compose_includes(self):
        """
        Verifies for each found compose.yml.j2:
        1. BASE_INCLUDE is present exactly once
        2. If no host‑mode is set, NET_INCLUDE must appear exactly once
        3. BASE_INCLUDE appears before NET_INCLUDE when both are required
        4. Only allowed lines appear before BASE_INCLUDE (invalid lines issue warnings)
        """
        template_paths = sorted(PROJECT_ROOT.glob(self.TEMPLATE_PATTERN))
        self.assertTrue(
            template_paths, f"No templates found for pattern {self.TEMPLATE_PATTERN}"
        )

        for template_path in template_paths:
            with self.subTest(template=template_path):
                content = read_text(str(template_path))
                lines = content.splitlines()

                count_base = lines.count(self.BASE_INCLUDE)
                self.assertEqual(
                    count_base,
                    1,
                    f"{template_path}: '{self.BASE_INCLUDE}' occurs {count_base} times, expected once",
                )

                host_mode = self.HOST_MODE in content

                count_net = sum(1 for line in lines if self.NET_INCLUDE_RE.search(line))
                if host_mode:
                    self.assertLessEqual(
                        count_net,
                        1,
                        f"{template_path}: '{self.NET_INCLUDE}' occurs {count_net} times with host networking, expected 0 or 1",
                    )
                else:
                    self.assertEqual(
                        count_net,
                        1,
                        f"{template_path}: '{self.NET_INCLUDE}' occurs {count_net} times, expected once",
                    )

                if count_base and count_net:
                    idx_base = lines.index(self.BASE_INCLUDE)
                    idx_net = next(
                        i
                        for i, line in enumerate(lines)
                        if self.NET_INCLUDE_RE.search(line)
                    )
                    self.assertLess(
                        idx_base,
                        idx_net,
                        f"{template_path}: '{self.BASE_INCLUDE}' must come before '{self.NET_INCLUDE}'",
                    )


class TestServiceJournaldTag(unittest.TestCase):
    APPLICATION_ID = "web-app-pixelfed"
    MODES = ("compose", "swarm")
    SERVICE_BASE_INCLUDE = (
        "{% include 'roles/sys-svc-container/templates/base.yml.j2' %}"
    )
    LOGGING_LOOKUP = "{{ lookup('container_logging') | indent(4) }}"
    SERVICE_NAME_RE: ClassVar[re.Pattern] = re.compile(r"\{%\s*set\s+service_name\s*=")
    TEMPLATES: ClassVar[dict[str, tuple[str, str]]] = {
        "roles/sys-svc-container/templates/base.yml.j2": ("services:\n  svc:\n", "svc"),
        "roles/svc-db-redis/templates/service.yml.j2": ("services:\n", "redis"),
        "roles/sys-svc-rdbms/templates/services/mariadb.yml.j2": (
            "services:\n",
            "database",
        ),
    }

    HAND_WRITTEN_LOGGING: ClassVar[re.Pattern] = re.compile(
        r"^[ \t]*logging:[ \t]*\n[ \t]+driver:", re.MULTILINE
    )

    def _render_service(self, template, mode):
        env = Environment(
            loader=ChoiceLoader(
                [
                    DictLoader(
                        {
                            "roles/sys-svc-container/templates/resource.yml.j2": "",
                            "roles/sys-svc-container/templates/deploy.yml.j2": "",
                        }
                    ),
                    FileSystemLoader(str(PROJECT_ROOT)),
                ]
            ),
            trim_blocks=True,
            lstrip_blocks=False,
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        env.filters["has_env"] = lambda _app: False
        env.filters["entity_name"] = entity_name

        def _lookup(name, *args, **_kwargs):
            if name == "container_logging":
                return render_logging(self.APPLICATION_ID)
            if name == "database":
                return {"local": True, "host": "database"}.get(args[1], "x")
            return ""

        env.globals["lookup"] = _lookup
        rendered = env.get_template(template).render(
            application_id=self.APPLICATION_ID,
            DEPLOYMENT_MODE=mode,
            IS_COMPOSE_MODE=mode == "compose",
            IS_SWARM_MODE=mode == "swarm",
            DOCKER_RESTART_POLICY="unless-stopped",
        )
        prefix, key = self.TEMPLATES[template]
        return load_yaml_str(f"{prefix}{rendered}")["services"][key]

    def test_every_service_logs_its_application_id_as_tag_and_label(self):
        for template in self.TEMPLATES:
            for mode in self.MODES:
                with self.subTest(template=template, mode=mode):
                    service = self._render_service(template, mode)
                    self.assertEqual(
                        service["logging"],
                        {
                            "driver": "journald",
                            "options": {
                                "tag": self.APPLICATION_ID,
                                "labels": LOG_LABEL,
                            },
                        },
                    )
                    self.assertEqual(
                        service["labels"], {LOG_LABEL: self.APPLICATION_ID}
                    )

    def test_templates_take_logging_from_the_shared_partial(self):
        for template in self.TEMPLATES:
            text = read_text(str(PROJECT_ROOT / template))
            with self.subTest(template=template):
                self.assertIn(self.LOGGING_LOOKUP, text)
                self.assertNotIn("driver: journald", text)

    def test_all_templates_render_the_same_logging(self):
        for mode in self.MODES:
            with self.subTest(mode=mode):
                rendered = [
                    self._render_service(template, mode)["logging"]
                    for template in self.TEMPLATES
                ]
                self.assertTrue(all(r == rendered[0] for r in rendered), rendered)

    def test_no_role_writes_its_own_logging_block(self):
        offenders = [
            str(path.relative_to(PROJECT_ROOT))
            for path in sorted(PROJECT_ROOT.glob("roles/*/templates/**/*.j2"))
            if self.HAND_WRITTEN_LOGGING.search(read_text(str(path)))
        ]
        self.assertEqual(
            offenders,
            [],
            "every compose service takes its logging from "
            f"{self.LOGGING_LOOKUP}, so its journald tag and label follow the "
            "one logging contract",
        )

    def test_every_service_of_an_opted_in_role_includes_the_service_base(self):
        opted_in = []
        for services_path in sorted(
            PROJECT_ROOT.glob(f"roles/*/{ROLE_FILE_META_SERVICES}")
        ):
            role = services_path.parent.parent.name
            wazuh = (load_yaml_str(read_text(str(services_path))) or {}).get("wazuh")
            if entity_name(role) == "wazuh" or not isinstance(wazuh, dict):
                continue
            if "rule_block" not in wazuh:
                continue
            opted_in.append(role)
            template = read_text(
                str(PROJECT_ROOT / "roles" / role / ROLE_FILE_TEMPL_COMPOSE)
            )
            with self.subTest(role=role):
                self.assertEqual(
                    template.count(self.SERVICE_BASE_INCLUDE),
                    len(self.SERVICE_NAME_RE.findall(template)),
                    f"{role}: every service block must include the service base, "
                    "so its journald tag is set",
                )
        self.assertIn(self.APPLICATION_ID, opted_in)


if __name__ == "__main__":
    unittest.main()
