import json
import re
import unittest
import zlib
from typing import ClassVar

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    Undefined,
    select_autoescape,
)

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT


class _PlaceholderUndefined(Undefined):
    def __str__(self):
        return f"U_{self._undefined_name}"

    def __bool__(self):
        return True

    def __iter__(self):
        yield _PlaceholderUndefined(name=f"{self._undefined_name}_item")

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _PlaceholderUndefined(name=f"{self._undefined_name}_{name}")


class _PassthroughMap(dict):
    def __contains__(self, _name):
        return True

    def __missing__(self, _name):
        return lambda value, *_args, **_kwargs: value

    def get(self, name, _fallback=None):
        return self[name]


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

    def test_docker_compose_includes(self):  # nocheck: test.text-presence -- repository-wide lint over every compose template  # fmt: skip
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
    LOGGING_TEMPLATE = "roles/sys-svc-container/templates/logging.yml.j2"
    LOGGING_LOOKUP = f"{{{{ lookup('template', '{LOGGING_TEMPLATE}') | indent(4) }}}}"
    DOCKER_LOG_LABEL = load_yaml_str(
        read_text(str(PROJECT_ROOT / "group_vars/all/22_logging.yml"))
    )["DOCKER_LOG_LABEL"]
    BLOCK_LOOKUP_PREFIXES = ("container_", "compose_", "depends_on")
    FALSY_LOOKUPS = frozenset(
        {"database", "objstore", "engine", "sso", "gpu", "applications"}
    )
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

    def _render_logging(self, env, variables, template_vars):
        """
        Args:
            env: Jinja environment the calling template renders with.
            variables: variables of the calling template.
            template_vars: ``template_vars`` passed to ``lookup('template')``.

        Returns:
            The shared logging template rendered for ``variables``.
        """
        return env.get_template(self.LOGGING_TEMPLATE).render(
            {**variables, **(template_vars or {})}
        )

    def _logging_contract(self, application_id):
        """
        Args:
            application_id: application whose logging contract renders.

        Returns:
            The shared logging template rendered for ``application_id``,
            parsed as YAML.
        """
        env = Environment(
            loader=FileSystemLoader(str(PROJECT_ROOT)),
            trim_blocks=True,
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
        )
        env.filters["to_json"] = json.dumps
        return load_yaml_str(
            self._render_logging(
                env,
                {
                    "application_id": application_id,
                    "DOCKER_LOG_LABEL": self.DOCKER_LOG_LABEL,
                },
                None,
            )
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
        env.filters["to_json"] = json.dumps
        variables = {
            "application_id": self.APPLICATION_ID,
            "DEPLOYMENT_MODE": mode,
            "IS_COMPOSE_MODE": mode == "compose",
            "IS_SWARM_MODE": mode == "swarm",
            "DOCKER_RESTART_POLICY": "unless-stopped",
            "DOCKER_LOG_LABEL": self.DOCKER_LOG_LABEL,
        }

        def _lookup(name, *args, **kwargs):
            if name == "template" and args[0] == self.LOGGING_TEMPLATE:
                return self._render_logging(env, variables, kwargs.get("template_vars"))
            if name == "database":
                return {
                    "local": True,
                    "host": "database",
                    "image": "x",
                    "version": "x",
                    "env": "x",
                    "realign_target": "x",
                    "realign_config": "x",
                }[args[1]]
            return ""

        env.globals["lookup"] = _lookup
        rendered = env.get_template(template).render(variables)
        prefix, key = self.TEMPLATES[template]
        return load_yaml_str(f"{prefix}{rendered}")["services"][key]

    def test_every_service_logs_its_application_id_as_tag_and_label(self):
        contract = self._logging_contract(self.APPLICATION_ID)
        for template in self.TEMPLATES:
            for mode in self.MODES:
                with self.subTest(template=template, mode=mode):
                    service = self._render_service(template, mode)
                    self.assertEqual(service["logging"], contract["logging"])
                    self.assertEqual(service["labels"], contract["labels"])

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
            if path != PROJECT_ROOT / self.LOGGING_TEMPLATE
            and self.HAND_WRITTEN_LOGGING.search(read_text(str(path)))
        ]
        self.assertEqual(
            offenders,
            [],
            "every compose service takes its logging from "
            f"{self.LOGGING_LOOKUP}, so its journald tag and label follow the "
            "one logging contract",
        )

    def _render_compose(self, role, mode, templates=None):
        """
        Args:
            role: application id whose ``templates/compose.yml.j2`` renders.
            mode: deployment mode, ``compose`` or ``swarm``.
            templates: in-memory templates by loader path, shadowing the repo.

        Returns:
            The rendered compose file parsed as YAML. Undefined variables and
            unknown lookups render as inert placeholders, so only the service
            structure and the shared logging template output are real.
        """
        compose = mode == "compose"
        variables = {
            "application_id": role,
            "DEPLOYMENT_MODE": mode,
            "compose_mode": mode,
            "IS_COMPOSE_MODE": compose,
            "IS_SWARM_MODE": not compose,
            "DOCKER_RESTART_POLICY": "unless-stopped",
            "DOCKER_LOG_LABEL": self.DOCKER_LOG_LABEL,
            "groups": {},
        }
        env = Environment(
            loader=ChoiceLoader(
                [
                    DictLoader(
                        {
                            "roles/sys-svc-container/templates/resource.yml.j2": "",
                            "roles/sys-svc-container/templates/deploy.yml.j2": "",
                            **(templates or {}),
                        }
                    ),
                    FileSystemLoader(str(PROJECT_ROOT)),
                ]
            ),
            trim_blocks=True,
            lstrip_blocks=True,
            undefined=_PlaceholderUndefined,
            autoescape=select_autoescape(),
        )
        env.filters = _PassthroughMap(
            env.filters,
            to_json=lambda value, *_args, **_kwargs: json.dumps(value, default=str),
            hash=lambda value, *_args: str(zlib.crc32(str(value).encode())),
        )
        env.tests = _PassthroughMap(env.tests)

        stubs = {
            "compose_restart": lambda *_args: (
                'restart: "unless-stopped"' if compose else ""
            ),
            "compose_only": lambda *args: f"{args[0]}: {args[1]}" if compose else "",
            "compose_volumes": lambda *_args: "volumes:",
            "compose_networks": lambda *_args: "networks:",
        }

        def _lookup(name, *args, **kwargs):
            if name == "template" and args[0] == self.LOGGING_TEMPLATE:
                return self._render_logging(env, variables, kwargs.get("template_vars"))
            if name == "template":
                return "build:\n  context: ."
            if name in stubs:
                return stubs[name](*args)
            if name in self.FALSY_LOOKUPS:
                return ""
            payload = repr((name, args, sorted(kwargs.items())))
            token = f"L_{name}_{zlib.crc32(payload.encode())}"
            if name.startswith(self.BLOCK_LOOKUP_PREFIXES):
                return f"{token}:"
            return token

        env.globals.update(lookup=_lookup, query=lambda *_args, **_kwargs: [])
        rendered = env.get_template(f"roles/{role}/{ROLE_FILE_TEMPL_COMPOSE}").render(
            variables
        )
        return load_yaml_str(rendered)

    def _services_without_logging_contract(self, role, mode, templates=None):
        """
        Args:
            role: application id whose compose file is checked.
            mode: deployment mode, ``compose`` or ``swarm``.
            templates: in-memory templates by loader path, shadowing the repo.

        Returns:
            The rendered service names, and those whose ``logging`` differs
            from what the shared logging template renders for ``role`` or
            whose ``labels`` lack its label.
        """
        contract = self._logging_contract(role)
        services = self._render_compose(role, mode, templates)["services"]
        offenders = [
            name
            for name, service in services.items()
            if service.get("logging") != contract["logging"]
            or not contract["labels"].items() <= (service.get("labels") or {}).items()
        ]
        return list(services), offenders

    def test_every_service_of_an_opted_in_role_logs_through_the_shared_logging_template(
        self,
    ):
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
            for mode in self.MODES:
                with self.subTest(role=role, mode=mode):
                    _services, offenders = self._services_without_logging_contract(
                        role, mode
                    )
                    self.assertFalse(
                        offenders,
                        f"{role}: these services miss the journald tag and label "
                        f"of {self.LOGGING_TEMPLATE}",
                    )
        self.assertIn(self.APPLICATION_ID, opted_in)

    def test_the_logging_contract_check_flags_a_service_without_it(self):
        role = self.APPLICATION_ID
        template = (
            "services:\n"
            "  logged:\n"
            "    {% include 'roles/sys-svc-container/templates/base.yml.j2' %}\n"
            "  unlogged:\n"
            "    {{ lookup('compose_restart') }}\n"
            "    {{ lookup('container_image', application_id, 'unlogged') }}\n"
        )
        for mode in self.MODES:
            with self.subTest(mode=mode):
                services, offenders = self._services_without_logging_contract(
                    role, mode, {f"roles/{role}/{ROLE_FILE_TEMPL_COMPOSE}": template}
                )
                logged = sorted(set(services) - set(offenders))
                self.assertIn("unlogged", offenders)
                self.assertIn("logged", logged)


if __name__ == "__main__":
    unittest.main()
