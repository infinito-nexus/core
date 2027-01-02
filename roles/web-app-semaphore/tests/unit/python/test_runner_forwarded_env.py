# covers: roles/web-app-semaphore/** roles/web-app-semaphore/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-container/templates/logging.yml.j2
from __future__ import annotations

import json
import unittest
from urllib.parse import urlsplit
from urllib.request import proxy_bypass_environment

from jinja2 import DictLoader, Environment, select_autoescape

from plugins.filter.dotenv import dotenv_quote, dotenv_unquote
from utils.cache.files import PROJECT_ROOT, read_text

from .test_workspace_runner import EGRESS, TOKEN, image_env, proxy_env, render

EXPORT_ENV = "roles/web-app-semaphore/templates/env/export-runner.j2"
TASK_ENV = "roles/web-app-semaphore/templates/env/task-runner.j2"
CONTAINER_ENV = "roles/sys-svc-container/templates/env.j2"
FORWARDED = "SEMAPHORE_FORWARDED_ENV_VARS"
PROXY_NAMES = ("EGRESS_PROXY", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
REQUIRED = ("EGRESS_PROXY", "HTTPS_PROXY")
PROXY_RUNNERS = ("workspace runner", "export runner")


def env_templates():
    """Returns:
    A Jinja environment that renders the runner env templates the way the
    template module renders them.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
        loader=DictLoader(
            {
                EXPORT_ENV: read_text(str(PROJECT_ROOT / EXPORT_ENV)),
                TASK_ENV: read_text(str(PROJECT_ROOT / TASK_ENV)),
                CONTAINER_ENV: "",
            }
        ),
    )
    environment.filters["to_json"] = json.dumps
    environment.filters["dotenv_quote"] = dotenv_quote
    environment.filters["bool"] = bool
    environment.filters["combine"] = lambda base, extra: {**base, **extra}
    environment.filters["urlsplit"] = lambda url, part: getattr(urlsplit(url), part)
    return environment


def env_values():
    """Returns:
    The role variables the runner env templates read.
    """
    return {
        "SEMAPHORE_WEB_ROOT": "https://semaphore.example.org",
        "SEMAPHORE_RUNNER_SERVER_URL": "http://semaphore:3000",
        "SEMAPHORE_RUNNER_TMP": "/tmp/semaphore",
        "SEMAPHORE_RUNNER_TOKEN_FILE": TOKEN,
        "SEMAPHORE_RUNNER_PROXY_ENV": proxy_env(EGRESS),
        "SEMAPHORE_RUNNER_IMAGE_ENV": image_env(),
        "SEMAPHORE_DEPLOY_ENABLED": False,
    }


def parse_env(text):
    """Args:
    text: a rendered env file.

    Returns:
        Its entries as ``{name: value}`` with every value unquoted.
    """
    pairs = [line.split("=", 1) for line in text.splitlines() if "=" in line]
    return {name: dotenv_unquote(value) for name, value in pairs}


def render_env(name):
    """Args:
    name: the path of a runner env template, :data:`EXPORT_ENV` or :data:`TASK_ENV`.

    Returns:
        That runner's env, see :func:`parse_env`.
    """
    template = env_templates().get_template(name)
    return parse_env(template.render(env_values()))


def forwarding_findings(env, image):
    """Args:
    env: the environment of a runner, ``{name: value}``.
    image: the names of the runner image's environment its tasks read.

    Returns:
        Why a task or a git child of that runner would miss a proxy variable
        the runner sets or a variable of its image, or would get one it does
        not set.
    """
    if FORWARDED not in env:
        return [f"the runner sets no {FORWARDED}"]
    forwarded = json.loads(env[FORWARDED])
    expected = sorted([name for name in PROXY_NAMES if name in env] + list(image))
    if sorted(forwarded) != expected:
        return [f"{FORWARDED} names {sorted(forwarded)}, the runner sets {expected}"]
    return []


def request_proxy(env, url):
    """Args:
    env: the environment of a runner, ``{name: value}``.
    url: the URL the runner requests.

    Returns:
        The proxy the runner's HTTP client sends that request through, empty
        when it connects to the host directly.
    """
    parts = urlsplit(url)
    if proxy_bypass_environment(parts.netloc, {"no": env.get("NO_PROXY", "")}):
        return ""
    return env.get(f"{parts.scheme.upper()}_PROXY", "")


class RunnerForwardedEnvTests(unittest.TestCase):
    def runners(self):
        return {
            "workspace runner": (
                render()["services"]["runner"]["environment"],
                image_env(),
            ),
            "export runner": (render_env(EXPORT_ENV), []),
            "task runner": (render_env(TASK_ENV), image_env()),
        }

    def test_each_runner_forwards_exactly_its_proxy_and_image_variables(self):
        for name, (env, image) in self.runners().items():
            with self.subTest(name):
                self.assertEqual(forwarding_findings(env, image), [])

    def test_each_proxy_runner_sets_its_proxy(self):
        runners = self.runners()
        for name in PROXY_RUNNERS:
            env, _ = runners[name]
            with self.subTest(name):
                self.assertEqual(
                    {key: env.get(key) for key in REQUIRED},
                    {"EGRESS_PROXY": EGRESS, "HTTPS_PROXY": f"http://{EGRESS}"},
                )

    def test_the_export_runner_polls_the_server_past_its_egress_proxy(self):
        env = render_env(EXPORT_ENV)
        self.assertEqual(request_proxy(env, env["SEMAPHORE_WEB_ROOT"]), "")

    def test_the_export_runner_still_reaches_other_hosts_through_its_proxy(self):
        env = render_env(EXPORT_ENV)
        for url in ("https://auth.example.org/realms/main", "http://s3.example.org"):
            with self.subTest(url):
                self.assertEqual(request_proxy(env, url), f"http://{EGRESS}")

    def test_negative_control_an_export_runner_without_the_bypass_polls_through_the_proxy(
        self,
    ):
        env = {**render_env(EXPORT_ENV), "NO_PROXY": ""}
        self.assertEqual(
            request_proxy(env, env["SEMAPHORE_WEB_ROOT"]), f"http://{EGRESS}"
        )

    def test_negative_control_a_dropped_name_is_found(self):
        for name, (env, image) in self.runners().items():
            with self.subTest(name):
                forwarded = json.loads(env[FORWARDED])[1:]
                planted = {**env, FORWARDED: json.dumps(forwarded)}
                self.assertEqual(len(forwarding_findings(planted, image)), 1)

    def test_negative_control_a_runner_without_the_list_is_found(self):
        for name, (env, image) in self.runners().items():
            with self.subTest(name):
                planted = {key: value for key, value in env.items() if key != FORWARDED}
                self.assertEqual(
                    forwarding_findings(planted, image),
                    [f"the runner sets no {FORWARDED}"],
                )


if __name__ == "__main__":
    unittest.main()
