from __future__ import annotations

import base64
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles" / "svc-net-platform-monitoring"
ROLE_VARS = ROLE_DIR / ROLE_FILE_VARS_MAIN
AGENT_STATE = ROLE_DIR / "tasks" / "01_agent_state.yml"
AGENT_TASKS = ROLE_DIR / "tasks" / "02_agent.yml"


def conditions(task):
    """Args:
    task: one task as Ansible reads it.

    Returns:
        Its ``when`` conditions as a list.
    """
    found = task.get("when") or []
    return found if isinstance(found, list) else [found]


def leaves(tasks, outer=()):
    """Args:
    tasks: a task list as Ansible reads it.
    outer: the ``when`` conditions of the blocks around ``tasks``.

    Returns:
        ``(task, conditions)`` of every task below ``tasks`` that is no
        block, with the conditions of its blocks before its own.
    """
    found = []
    for task in tasks:
        guards = (*outer, *conditions(task))
        if "block" in task:
            found += leaves(task["block"], guards)
        else:
            found.append((task, guards))
    return found


def agent_install():
    return next(task for task in load_yaml_any(str(AGENT_TASKS)) if "block" in task)


class AgentInstallTests(unittest.TestCase):
    def install_steps(self, script_before, marker_before, download_fails, ours=True):
        """Args:
        script_before: whether the host holds an agent script before the run.
        marker_before: whether it holds the marker before the run.
        download_fails: whether ``get_url_retry`` fails.
        ours: whether the marker records the SHA-256 the script has.

        Returns:
            The effect of ``01_agent_state.yml`` and ``02_agent.yml`` as their
            ``when`` conditions decide it: the script left after the run, or
            ``"refused"``, the marker left and whether the run failed.
        """
        variables = load_yaml(str(ROLE_VARS))
        recorded = "a" * 64 if ours else "b" * 64
        facts = {
            "platform_monitoring_agent_script": {
                "stat": {"exists": script_before, "checksum": "a" * 64}
            },
            "platform_monitoring_agent_marker": {"stat": {"exists": marker_before}},
            "platform_monitoring_agent_record": {
                "content": base64.b64encode(f"{recorded}\n".encode()).decode()
            },
        }
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters["bool"] = lambda value: value is True or value == "True"
        env.filters["b64decode"] = lambda value: base64.b64decode(value).decode()
        facts["CHECKMK_AGENT_OURS"] = (
            env.from_string(variables["CHECKMK_AGENT_OURS"]).render(**facts).strip()
        )

        def runs(guards):
            return all(env.compile_expression(c)(**facts) for c in guards)

        marker = marker_before
        for task, guards in leaves(load_yaml_any(str(AGENT_STATE))):
            if "ansible.builtin.file" in task and runs(guards):
                marker = False
        tasks = load_yaml_any(str(AGENT_TASKS))
        refusal = next(t for t in tasks if "ansible.builtin.fail" in t)
        if runs(conditions(refusal)):
            return "refused", marker, True
        install = agent_install()
        script = script_before or not download_fails
        if not download_fails:
            return script, True, False
        for task, guards in leaves(install["rescue"]):
            if "ansible.builtin.file" in task and runs(guards):
                if task["ansible.builtin.file"]["path"] == "{{ CHECKMK_AGENT_SCRIPT }}":
                    script = False
                else:
                    marker = False
        return script, marker, True

    def agent_state(self, script, marker):
        """Args:
        script: the SHA-256 of the agent script on the host, None without one.
        marker: what the marker holds, None without one.

        Returns:
            The jinja environment and the facts ``01_agent_state.yml``
            gathers, with ``CHECKMK_AGENT_OURS`` rendered and the SHA-256
            the platform injects.
        """
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters["bool"] = lambda value: value is True or value == "True"
        env.filters["b64decode"] = lambda value: base64.b64decode(value).decode()
        facts = {
            "CHECKMK_AGENT_SHA256": "a" * 64,
            "platform_monitoring_agent_script": {
                "stat": {"exists": script is not None, "checksum": script}
            },
            "platform_monitoring_agent_marker": {
                "stat": {"exists": marker is not None}
            },
            "platform_monitoring_agent_record": {
                "content": base64.b64encode((marker or "").encode()).decode()
            },
        }
        ours = load_yaml(str(ROLE_VARS))["CHECKMK_AGENT_OURS"]
        facts["CHECKMK_AGENT_OURS"] = env.from_string(ours).render(**facts).strip()
        return env, facts

    def test_a_deploy_cut_off_at_any_task_never_locks_out_the_next_one(self):
        tasks = agent_install()["block"]
        for before in (None, "a" * 64, "b" * 64):
            for done in range(len(tasks) + 1):
                with self.subTest(before=(before or "none")[:4], done=done):
                    script, marker = before, before
                    env, facts = self.agent_state(script, marker)
                    for task in tasks[:done]:
                        if "get_url_retry" in task:
                            script = facts["CHECKMK_AGENT_SHA256"]
                            continue
                        content = task["ansible.builtin.copy"]["content"]
                        marker = env.from_string(content).render(**facts)
                    _, left = self.agent_state(script, marker)
                    self.assertTrue(
                        script is None or left["CHECKMK_AGENT_OURS"] == "True"
                    )

    def test_a_foreign_agent_is_never_replaced_or_marked(self):
        self.assertEqual(
            self.install_steps(True, False, False), ("refused", False, True)
        )

    def test_an_agent_another_install_changed_is_left_and_unmarked(self):
        self.assertEqual(
            self.install_steps(True, True, False, ours=False), ("refused", False, True)
        )

    def test_a_first_download_installs_the_script_and_its_marker(self):
        self.assertEqual(self.install_steps(False, False, False), (True, True, False))

    def test_a_failed_first_download_leaves_neither_script_nor_marker(self):
        self.assertEqual(self.install_steps(False, False, True), (False, False, True))

    def test_a_rerun_updates_its_own_agent_and_keeps_it_on_failure(self):
        self.assertEqual(self.install_steps(True, True, False), (True, True, False))
        self.assertEqual(self.install_steps(True, True, True), (True, True, True))


if __name__ == "__main__":
    unittest.main()
