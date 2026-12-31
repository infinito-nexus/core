# covers: roles/web-app-atmo/** roles/web-app-atmo/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
import unittest

from jinja2 import DictLoader, Environment, StrictUndefined

from utils.cache.files import read_text
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml, load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-atmo"
DOCKERFILE = ROLE / "files" / "Dockerfile"
TEMPLATE = f"roles/web-app-atmo/{ROLE_FILE_TEMPL_COMPOSE}"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}
USER_IDS = ("ATMO_UID", "ATMO_GID")


def _role_user_ids() -> dict[str, str]:
    """Returns:
    ``USER_IDS`` of the role's vars/main.yml, resolved through the users the
    roles declare as the role's ``users`` lookup resolves them.
    """
    declared = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
    users = get_user_defaults()
    environment = Environment(undefined=StrictUndefined, autoescape=False)  # noqa: S701 - renders a plain id, not markup
    environment.globals["lookup"] = lambda kind, key: {"users": users}[kind][key]
    return {name: environment.from_string(declared[name]).render() for name in USER_IDS}


VARIABLES = {
    **_role_user_ids(),
    "application_id": "web-app-atmo",
    "container_port": "8080",
    "container_hostname": "atmo-host",
    "DOCKER_BIND_HOST": "127.0.0.1",
    "ATMO_NODE_BASE": "node:26-slim",
    "ATMO_REPO_URL": "https://github.com/flo-bit/atmo-events.git",
    "ATMO_REF": "83e3d1067a5c13de2e850ad290f62de82a727923",
    "ATMO_SIGNUP_PDS": "https://api.bluesky.example.org/",
    "ATMO_DATA_DIR": "/data",
    "ATMO_SCRIPTS": "/opt/atmo",
    "ATMO_DOMAIN": "rsvp.example.org",
    "ATMO_TLD": "org",
    "ATMO_CONTAINER": "atmo",
    "ATMO_CRON_CONTAINER": "atmo-cron",
}


def _lookup(name, *terms, **_kwargs):
    if name == "template":
        return "build:\n  context: .\n  dockerfile: Dockerfile"
    if name == "container_image":
        return f'image: "{terms[1]}_custom:26-slim"'
    if name == "compose_only":
        return f"{terms[0]}: {terms[1]}"
    return ""


def render(timer_in_nodered: bool = False) -> dict:
    """Render the compose template with stubbed lookups.

    Args:
        timer_in_nodered: value of ``ATMO_TIMER_IN_NODERED``.

    Returns:
        The ``services`` mapping of the rendered file.
    """
    environment = Environment(
        loader=DictLoader(
            {**INCLUDES, TEMPLATE: read_text(str(PROJECT_ROOT / TEMPLATE))}
        ),
        undefined=StrictUndefined,
        autoescape=False,  # noqa: S701 - renders a compose YAML file, not markup
    )
    environment.globals["lookup"] = _lookup
    environment.filters["bool"] = bool
    rendered = environment.get_template(TEMPLATE).render(
        **VARIABLES, ATMO_TIMER_IN_NODERED=timer_in_nodered
    )
    return load_yaml_str(rendered)["services"]


class TestComposeTemplate(unittest.TestCase):
    def test_the_cron_sidecar_never_runs_beside_the_timer_of_nodered(self):
        self.assertEqual(set(render()), {"atmo", "cron"})
        self.assertEqual(set(render(timer_in_nodered=True)), {"atmo"})

    def test_atmo_runs_the_upstream_worker_under_wrangler_with_persistent_bindings(
        self,
    ):
        command = render()["atmo"]["command"]
        self.assertEqual(command[:3], ["node_modules/.bin/wrangler", "dev", "--local"])
        pairs = dict(zip(command[3::2], command[4::2], strict=False))
        self.assertEqual(pairs["--ip"], "0.0.0.0")  # noqa: S104 - asserts the bind the template renders inside the container
        self.assertEqual(pairs["--port"], "8080")
        self.assertEqual(pairs["--persist-to"], "/data")
        self.assertEqual(pairs["--local-upstream"], "rsvp.example.org")
        self.assertEqual(pairs["--upstream-protocol"], "https")
        self.assertIn("--show-interactive-dev-session=false", command)

    def test_atmo_is_built_from_the_pinned_upstream_ref(self):
        build = render()["atmo"]["build"]
        self.assertEqual(build["dockerfile"], "Dockerfile")
        self.assertEqual(build["args"]["ATMO_REF"], VARIABLES["ATMO_REF"])
        self.assertEqual(build["args"]["ATMO_REPO_URL"], VARIABLES["ATMO_REPO_URL"])
        self.assertEqual(build["args"]["ATMO_SIGNUP_PDS"], VARIABLES["ATMO_SIGNUP_PDS"])

    def test_the_sidecar_reuses_the_built_image_without_pulling(self):
        services = render()
        cron = services["cron"]
        self.assertEqual(cron["image"], services["atmo"]["image"])
        self.assertEqual(cron["pull_policy"], "never")
        self.assertNotIn("build", cron)
        self.assertEqual(cron["command"], ["python3", "/opt/atmo/cron.py", "run"])


class TestDockerfile(unittest.TestCase):
    def setUp(self):
        self.text = read_text(str(ROLE / "files" / "Dockerfile"))

    def test_every_build_arg_is_declared_without_a_default(self):
        args = {
            line.split()[1]
            for line in self.text.splitlines()
            if line.startswith("ARG ")
        }
        self.assertTrue(all("=" not in arg for arg in args))
        passed = set(render()["atmo"]["build"]["args"])
        self.assertEqual(args, passed)


if __name__ == "__main__":
    unittest.main()
