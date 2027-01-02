"""A real Semaphore with its database and one runner, in the versions the roles pin."""

from __future__ import annotations

import importlib
import json
import secrets
import tempfile
from base64 import b64encode
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import requests

from tests.utils.compose_lab import Stack, image, service
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    import unittest

UNIT = "roles.web-app-semaphore.tests.unit.python"
_volumes = importlib.import_module(f"{UNIT}._volumes")
_env = importlib.import_module(f"{UNIT}.templates.test_env")
_keycloak = importlib.import_module(
    "roles.web-app-keycloak.tests.external.python._keycloak_lab"
)

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
FIXTURES = Path(__file__).parent / "fixtures"
SERVER = ("semaphore", 3000, "/api/ping")
ADMIN = "administrator"
LAB_NAME = "lab-deploy"
ANSWER_SECONDS = 30
FINISHED = {"success", "error", "stopped"}


class Job(NamedTuple):
    """
    Args:
        folder: the folder of the runner the script lies in.
        script: the script a template runs.
        survey: the variables an order has to give.
        variables: the variables of its environment.
    """

    folder: str
    script: str
    survey: tuple[str, ...]
    variables: dict[str, str]


WAIT = Job("/jobs", "wait.sh", ("SECONDS_TO_RUN",), {})


def start_service() -> dict:
    """
    Returns:
        What the role adds to the server so that it settles unfinished tasks:
        the command, the mounts and the settings.
    """
    source = read_text(str(ROLE / ROLE_FILE_VARS_MAIN))
    variables = load_yaml_str(source)
    settings = {
        key: variables[key]
        for key in ("SEMAPHORE_RESTART_SERVER", "SEMAPHORE_RESTART_CONFIG")
    }
    settings["SEMAPHORE_RESTART_QUEUE_HOURS"] = service(ROLE.name, "semaphore")[
        "restart"
    ]["queue_hours"]
    settings["SEMAPHORE_API_TOKEN_NAME"] = LAB_NAME
    settings["SEMAPHORE_API_TOKEN_MINUTES"] = variables["SEMAPHORE_API_TOKEN_MINUTES"]
    rendered = _env.render(read_text(str(_env.TEMPLATE)), **settings)
    declared = _volumes.load_volumes()
    files = variables["SEMAPHORE_START_FILES"]
    targets = [declared[name]["mounts"][0]["target"] for name in files]
    return {
        "command": ["python3", targets[0]],
        "environment": {
            key: value
            for key, value in rendered.items()
            if key.startswith("SEMAPHORE_RESTART_")
        },
        "volumes": [
            f"{ROLE}/files/python/{Path(target).name}:{target}:ro" for target in targets
        ],
    }


class Client:
    """
    Args:
        lab: the lab whose server this client asks.
        token: its bearer token, empty for none.
    """

    def __init__(self, lab: Lab, token: str = "") -> None:
        self.lab = lab
        self.session = requests.Session()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    def call(self, method: str, path: str, body: dict | None = None):
        """
        Args:
            method: the HTTP method.
            path: the path below the API root.
            body: the JSON body, None to send none.

        Returns:
            The decoded answer, None for an empty one.
        """
        root = self.lab.url("semaphore", 3000)
        answer = self.session.request(
            method, f"{root}/api{path}", json=body, timeout=ANSWER_SECONDS
        )
        if not answer.ok:
            raise AssertionError(
                f"{method} {path} answered {answer.status_code}: {answer.text[:300]}"
            )
        return answer.json() if answer.text.strip() else None


class Lab(Stack):
    """
    Args:
        folder: see :class:`Stack`.
        settles: whether the server starts through the role's program, else
            the way its image starts it.
    """

    def __init__(self, folder: Path, settles: bool) -> None:
        super().__init__(folder)
        self.password = secrets.token_hex(16)
        self.add(
            FIXTURES / "compose.yml",
            LAB_POSTGRES_IMAGE=image("svc-db-postgres", "postgres"),
            LAB_SEMAPHORE_IMAGE=image(ROLE.name, "semaphore"),
            LAB_PASSWORD=self.password,
            LAB_ENCRYPTION_KEY=b64encode(secrets.token_bytes(32)).decode(),
            LAB_JOBS=str(FIXTURES / "jobs"),
            LAB_CORE=str(PROJECT_ROOT),
        )
        if settles:
            override = folder / "start.json"
            override.write_text(
                json.dumps({"services": {"semaphore": start_service()}})
            )
            self.add(override)
        self.admin = Client(self)

    def start_server(self) -> None:
        """Start the database and the server and sign the administrator in."""
        self.start(*SERVER)
        self.admin = self.sign_in(ADMIN, self.password)

    def restart_server(self) -> None:
        """Restart the server and wait until it answers."""
        self.restart(*SERVER)

    def query(self, file: str) -> str:
        """
        Args:
            file: a file below ``files/sql`` of the role.

        Returns:
            What the database answered, one line for each row.
        """
        return self.compose(
            *("exec", "--no-TTY", "database", "psql", "--username", "semaphore"),
            *("-qtA", "--set", "ON_ERROR_STOP=1", "--file", f"/sql/{file}"),
        )

    def keep_addresses(self) -> None:
        """Apply the rule of every deploy that each account keeps a real address."""
        self.query("account/address.sql")

    def log_in(self, login: str, password: str) -> Client:
        """
        Args:
            login: the name of an account.
            password: its password.

        Returns:
            A client with a session of that account, which leaves no token.
        """
        session = Client(self)
        session.call("POST", "/auth/login", {"auth": login, "password": password})
        return session

    def sign_in(self, login: str, password: str) -> Client:
        """
        Args:
            login: the name of an account.
            password: its password.

        Returns:
            A client with a token of that account.
        """
        session = self.log_in(login, password)
        return Client(self, session.call("POST", "/user/tokens", {})["id"])

    def add_runner(self, parallel: int) -> None:
        """
        Args:
            parallel: how many tasks the runner takes at a time.
        """
        runner = {
            "name": "lab",
            "active": True,
            "registered": True,
            "is_default": True,
            "max_parallel_tasks": parallel,
        }
        self.add(LAB_RUNNER_TOKEN=self.admin.call("POST", "/runners", runner)["token"])
        self.compose("up", "--detach", "runner")

    def add_account(self, login: str) -> tuple[int, Client]:
        """
        Args:
            login: the name of the new account.

        Returns:
            Its id and a client that acts as it.
        """
        password = secrets.token_hex(16)
        account = {
            "username": login,
            "name": login,
            "email": f"{login}@example.com",
            "password": password,
        }
        user = self.admin.call("POST", "/users", account)["id"]
        return user, self.sign_in(login, password)

    def add_project(self, name: str, job: Job) -> tuple[int, int]:
        """
        Args:
            name: the name of the new project.
            job: what its template runs.

        Returns:
            Its id and the id of its template.
        """
        project = self.admin.call("POST", "/projects", {"name": name})["id"]
        own = {"project_id": project}

        def add(kind: str, **fields) -> int:
            path = f"/project/{project}/{kind}"
            return self.admin.call("POST", path, {**own, **fields})["id"]

        key = add("keys", name="nothing", type="none")
        repository = add(
            "repositories",
            name="jobs",
            git_url=job.folder,
            git_branch="",
            ssh_key_id=key,
        )
        environment = add(
            "environment", name="job", json="{}", env=json.dumps(job.variables)
        )
        return project, add(
            "templates",
            name=job.script,
            app="bash",
            playbook=job.script,
            arguments="[]",
            type="",
            repository_id=repository,
            environment_id=environment,
            allow_parallel_tasks=False,
            survey_vars=[
                {"name": n, "title": n, "type": "", "required": True, "target": "env"}
                for n in job.survey
            ],
        )

    def order(
        self, client: Client, project: int, template: int, **values: object
    ) -> int:
        """
        Args:
            client: who orders.
            project: the project of the template.
            template: what to run.
            values: the answers of its survey.

        Returns:
            The id of the task.
        """
        order = {
            "template_id": template,
            "environment": json.dumps({k: str(v) for k, v in values.items()}),
            "message": f"order of {len(values)} values",
        }
        return client.call("POST", f"/project/{project}/tasks", order)["id"]

    def tasks(self, project: int) -> dict[int, dict]:
        """
        Args:
            project: a project.

        Returns:
            Its tasks by their ids.
        """
        found = self.admin.call("GET", f"/project/{project}/tasks")
        return {task["id"]: task for task in found}

    def status(self, project: int, task: int) -> str:
        return self.tasks(project)[task]["status"]

    def output(self, project: int, task: int) -> list[str]:
        """
        Args:
            project: a project.
            task: one of its tasks.

        Returns:
            The lines the task printed.
        """
        lines = self.admin.call("GET", f"/project/{project}/tasks/{task}/output")
        return [line["output"] for line in lines]

    def answer(self, project: int, task: int, last: str) -> tuple[dict, list[str]]:
        """
        Args:
            project: a project.
            task: one of its tasks.
            last: how its last line starts. Semaphore stores the lines of a
                task later than its status, so only that line ends a success.

        Returns:
            The finished task and the lines it printed.
        """
        self.until(
            lambda: self.status(project, task) in FINISHED, f"the end of task {task}"
        )
        if self.status(project, task) == "success":
            self.until(
                lambda: any(
                    line.startswith(last) for line in self.output(project, task)
                ),
                f"the line {last} of task {task}",
            )
        return self.tasks(project)[task], self.output(project, task)


def start_with_keycloak(
    case: type[unittest.TestCase],
) -> tuple[Lab, _keycloak.KeycloakLab]:
    """
    Args:
        case: owns the stack, which its cleanup removes.

    Returns:
        A running Semaphore and a running Keycloak in one stack.
    """
    folder = tempfile.TemporaryDirectory()
    case.addClassCleanup(folder.cleanup)
    lab = Lab(Path(folder.name), settles=True)
    keycloak = _keycloak.KeycloakLab(lab)
    lab.pull(case("setUp"))
    case.addClassCleanup(lab.stop)
    keycloak.start()
    lab.start_server()
    return lab, keycloak
