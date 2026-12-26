import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml_str, load_yaml_any
from utils.docker.paths_utils import get_docker_paths
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT
from .test_directory_users_reaches_keycloak import (
    APPLICATIONS_LOOKUP,
    CONFIG_LOOKUP,
    KEYCLOAK,
    PLAYBOOK_TIMEOUT,
)

REALM = "probe"
FIRST_ID = "0f1e2d3c-0000-4000-8000-00000000000a"
SECOND_ID = "0f1e2d3c-0000-4000-8000-00000000000b"
THIRD_ID = "0f1e2d3c-0000-4000-8000-00000000000c"
CONSOLE = "security-admin-console"
ROLE = Path("roles") / KEYCLOAK
LINKED = (
    Path("group_vars/all/11_oidc.yml"),
    Path("roles/sys-svc-compose"),
    Path("roles/sys-svc-container"),
    Path("tasks/utils/once/flag.yml"),
)
LINKED_LOOKUPS = (
    "container.py",
    "container_address.py",
    "container_service.py",
    "path_absolute.py",
)
LINKED_FILTERS = ("dotenv.py", "get/entity_name.py")
ACTIONS = Path("action_plugins")
LOOKUPS = Path("lookup_plugins")
FILTERS = Path("filter_plugins")
SERVICE_FIELDS = ("events", "log_level", "name", "ports")
STUBBED_LOOKUPS = {"ca_injected": False, "database": "probe", "tls": True}
STUBBED_TASKS = ("utils/theme.yml", "03_manager_ops/manager_ops_on_host.yml")
INIT = Path("tasks/02_init.yml")
FILTER_KEY = "QUARKUS_LOG_FILTER__ORG_KEYCLOAK_EVENTS__IF_STARTS_WITH"
FIXTURES = Path(__file__).with_name("fixtures") / "event_log"
RECORDER = FIXTURES / "_record_restart.py"
STAND_INS = {
    Path("play.yml"): "play.yml",
    Path("bin/container"): "_container.py",
    Path("roles/svc-stack/tasks/consumer.yml"): "stack.yml",
    ACTIONS / "package.py": "_package.py",
    **{LOOKUPS / f"{name}.py": "_constant.py" for name in STUBBED_LOOKUPS},
}


def _link_repository(workdir: Path) -> None:
    """
    Args:
        workdir: where the play runs; gets the real roles, group variables,
            lookups and filters, and the stand-ins of ``fixtures/event_log``.
    """
    targets = {path: path for path in LINKED}
    targets |= {link: FIXTURES / name for link, name in STAND_INS.items()}
    for entry in (PROJECT_ROOT / ROLE).iterdir():
        if entry.name != "tasks":
            targets[ROLE / entry.name] = ROLE / entry.name
    for name in LINKED_LOOKUPS:
        targets[LOOKUPS / name] = Path("plugins/lookup") / name
    for name in LINKED_FILTERS:
        targets[FILTERS / Path(name).name] = Path("plugins/filter") / name
    for link, source in targets.items():
        (workdir / link).parent.mkdir(parents=True, exist_ok=True)
        (workdir / link).symlink_to(PROJECT_ROOT / source)


def _write_tasks(workdir: Path) -> None:
    """
    Args:
        workdir: where the play runs; gets the real tasks of the role. Of its
            init routine only the checks of the event log stay, and the theme
            and the realm updates do nothing.
    """
    tasks = workdir / ROLE / "tasks"
    shutil.copytree(PROJECT_ROOT / ROLE / "tasks", tasks)
    for name in STUBBED_TASKS:
        (tasks / name).write_text("---\n[]\n")
    checks = [
        task
        for task in load_yaml_any(str(PROJECT_ROOT / ROLE / INIT))
        if "KEYCLOAK_EVENT_LOG" in json.dumps(task)
    ]
    (workdir / ROLE / INIT).write_text(dump_yaml_str(checks))


def _write_lookups(workdir: Path) -> None:
    """
    Args:
        workdir: where the play runs; gets the lookups that would need an
            inventory, reduced to what the env template reads.
    """
    declared = load_yaml_any(str(PROJECT_ROOT / ROLE / ROLE_FILE_META_SERVICES))[
        "keycloak"
    ]
    service = {field: declared[field] for field in SERVICE_FIELDS}
    log = {**declared["events"]["log"], "sign_in_clients": [CONSOLE]}
    service["events"] = {**declared["events"], "log": log}
    applications = repr({KEYCLOAK: {"services": {"keycloak": service}}})
    bodies = {
        "applications": APPLICATIONS_LOOKUP.format(applications=applications),
        "config": CONFIG_LOOKUP.format(applications=applications),
    }
    for name, body in bodies.items():
        (workdir / LOOKUPS / f"{name}.py").write_text(body)


def _write_settings(workdir: Path) -> None:
    """
    Args:
        workdir: where the play runs; gets its configuration and the variables
            an inventory would hold.
    """
    actions = f"{workdir / ACTIONS}{os.pathsep}{PROJECT_ROOT / 'plugins/action'}"
    (workdir / "ansible.cfg").write_text(
        "[defaults]\n"
        f"roles_path = {workdir / 'roles'}\n"
        f"lookup_plugins = {workdir / LOOKUPS}\n"
        f"filter_plugins = {workdir / FILTERS}\n"
        f"action_plugins = {actions}\n"
        "retry_files_enabled = False\n"
    )
    clients = [{"clientId": name} for name in (REALM, "account-console", CONSOLE)]
    compositions = f"{workdir}{os.sep}"
    env_file = Path(get_docker_paths(KEYCLOAK, compositions)["files"]["env"])
    env_file.parent.mkdir(parents=True)
    variables = {
        "DIR_COMPOSITIONS": compositions,
        "KEYCLOAK_REALM": REALM,
        "KEYCLOAK_DICTIONARY_REALM": {"clients": clients},
        "KEYCLOAK_DEBUG_ENABLED": False,
        "KEYCLOAK_JAVASCRIPT_ENABLED": False,
        "KEYCLOAK_LOGOUT_PANEL_ENABLED": False,
        "KEYCLOAK_BOOTSTRAP_ADMIN_USERNAME": "bootstrap",
        "KEYCLOAK_BOOTSTRAP_ADMIN_PASSWORD": "probe-bootstrap",
        "KEYCLOAK_PERMANENT_ADMIN_USERNAME": "administrator",
        "KEYCLOAK_PERMANENT_ADMIN_PASSWORD": "probe-permanent",
        "OIDC": {"URL": "https://auth.example.test"},
        "PROBE_CUT_OFF_ID": "never",
        "PROBE_ENV_FILE": str(env_file),
        "PROBE_LOOKUPS": STUBBED_LOOKUPS,
        "PROBE_MARKER": str(workdir / "pending"),
        "PROBE_RECORDER": str(RECORDER),
    }
    (workdir / "extra.json").write_text(json.dumps(variables))


def _build(workdir: Path) -> dict[str, str]:
    """
    Args:
        workdir: an empty directory to build the fixture in.

    Returns:
        The environment ansible-playbook runs with.
    """
    _link_repository(workdir)
    _write_tasks(workdir)
    _write_lookups(workdir)
    _write_settings(workdir)
    return {
        **os.environ,
        "ANSIBLE_CONFIG": str(workdir / "ansible.cfg"),
        "PATH": f"{workdir / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "PROBE_REALM": REALM,
        "PYTHONPATH": str(PROJECT_ROOT),
    }


def _deploy(
    workdir: Path, env: dict[str, str], name: str, realm_id: str, **variables: object
) -> dict:
    """
    Args:
        workdir: the built fixture; it keeps the env file between deploys.
        env: the environment of ansible-playbook.
        name: name of this deploy, for the journal it writes.
        realm_id: the id Keycloak answers for the realm.
        variables: values replacing those of the play and the role.

    Returns:
        ``rc``, ``output``, the number of ``changed`` tasks, the ``events`` in
        their order and the filter of each ``restart``.
    """
    journal = workdir / f"journal-{name}"
    journal.touch()
    command = ["ansible-playbook", "-i", "localhost,", "-e", "@extra.json"]
    result = subprocess.run(
        [*command, "-e", json.dumps(variables), "play.yml"],
        cwd=str(workdir),
        env={**env, "PROBE_JOURNAL": str(journal), "PROBE_REALM_ID": realm_id},
        capture_output=True,
        text=True,
        check=False,
        timeout=PLAYBOOK_TIMEOUT,
    )
    changed = re.search(r"changed=(\d+)", result.stdout)
    entries = [json.loads(line) for line in read_text(str(journal)).splitlines()]
    return {
        "rc": result.returncode,
        "output": result.stdout + result.stderr,
        "changed": int(changed.group(1)) if changed else None,
        "events": [entry["event"] for entry in entries],
        "restarts": [
            re.search(rf"^{FILTER_KEY}=(.*)$", entry["env"], re.MULTILINE).group(1)
            for entry in entries
            if entry["event"] == "restart"
        ],
    }


class TestEventLogRestartsKeycloakOnce(unittest.TestCase):
    refused: ClassVar[dict] = {}
    first: ClassVar[dict] = {}
    second: ClassVar[dict] = {}
    recreated: ClassVar[dict] = {}
    cut_off: ClassVar[dict] = {}
    resumed: ClassVar[dict] = {}

    @classmethod
    def setUpClass(cls) -> None:
        if not shutil.which("ansible-playbook"):
            raise unittest.SkipTest("ansible-playbook not found")
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            env = _build(workdir)
            cls.refused = _deploy(
                workdir,
                env,
                "refused",
                FIRST_ID,
                KEYCLOAK_EVENT_LOG_TYPES=["REGISTRE"],
                MASK_CREDENTIALS_IN_LOGS=True,
            )
            cls.first = _deploy(workdir, env, "first", FIRST_ID)
            cls.second = _deploy(workdir, env, "second", FIRST_ID)
            cls.recreated = _deploy(workdir, env, "recreated", SECOND_ID)
            cls.cut_off = _deploy(
                workdir, env, "cut_off", THIRD_ID, PROBE_CUT_OFF_ID=THIRD_ID
            )
            cls.resumed = _deploy(workdir, env, "resumed", THIRD_ID)

    def setUp(self) -> None:
        for run in (self.first, self.second, self.recreated, self.resumed):
            self.assertEqual(run["rc"], 0, run["output"])

    def test_an_unknown_event_type_is_named_although_credentials_are_masked(self):
        self.assertNotEqual(self.refused["rc"], 0)
        self.assertIn("events.log.types names REGISTRE", self.refused["output"])
        self.assertEqual(self.refused["events"], [])

    def test_the_first_deploy_hides_every_sign_in_until_it_knows_the_realm(self):
        before, after = self.first["restarts"]
        self.assertNotIn("realmId", before)
        self.assertIn('type=\\"LOGIN\\"', before)
        self.assertIn(FIRST_ID, after)
        self.assertNotIn(CONSOLE, after)

    def test_the_role_signs_in_again_after_the_restart(self):
        self.assertEqual(self.first["events"], ["restart", "login"] * 2)

    def test_a_second_deploy_changes_nothing(self):
        self.assertEqual(self.second["changed"], 0, self.second["output"])
        self.assertEqual(self.second["events"], ["login"])

    def test_a_recreated_realm_replaces_the_id_in_the_filter(self):
        (after,) = self.recreated["restarts"]
        self.assertIn(SECOND_ID, after)
        self.assertNotIn(FIRST_ID, after)

    def test_a_deploy_cut_off_before_the_restart_is_made_up_for_by_the_next(self):
        self.assertNotEqual(self.cut_off["rc"], 0)
        self.assertEqual(self.cut_off["events"], ["login"], self.cut_off["output"])
        self.assertEqual(self.resumed["events"], ["restart", "login"])
        self.assertIn(THIRD_ID, self.resumed["restarts"][0])


if __name__ == "__main__":
    unittest.main()
