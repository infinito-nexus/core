# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** group_vars/**
from __future__ import annotations

import base64
import copy
import secrets
import string
import unittest
import uuid
from dataclasses import dataclass

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_USERS, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
GENERAL = PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"
BLOCK_KEYS = ("block", "rescue", "always")
ASSERT = "ansible.builtin.assert"
SET = "\\set "
RUNNER_TOKEN = "semaphore_workspace_token"
HOSTILE = {
    "a backslash": "x\\' \\! id",
    "a newline": "x\n\\! id",
}
OUTSIDE = "x;y"


@dataclass(frozen=True)
class Site:
    tasks: str
    template: str
    inputs: tuple[str, ...]


REVOKE = Site(
    "utils/admin.yml", "sql/project/revoke.sql.j2", ("semaphore_project_token",)
)
TOKEN_CHECK = "semaphore_project_token is match"
QUOTED_REVOKE = (
    "\\set token '{{ semaphore_project_token | replace(\"'\", \"''\") }}'\n"
    "DELETE FROM public.user__token WHERE id = :'token' RETURNING 'REVOKED';\n"
)
SITES = (
    Site(
        "utils/admin.yml",
        "sql/project/prepare.sql.j2",
        (
            "SEMAPHORE_ADMIN_USERNAME",
            "SEMAPHORE_API_TOKEN_NAME",
            "SEMAPHORE_API_TOKEN_MINUTES",
        ),
    ),
    REVOKE,
    Site(
        "04_breakglass_token.yml",
        "sql/breakglass/prune.sql.j2",
        ("SEMAPHORE_ADMIN_USERNAME", "SEMAPHORE_BREAKGLASS_TOKEN_NAME"),
    ),
    Site(
        "utils/project/converge.yml",
        "sql/project/runners.sql.j2",
        ("SEMAPHORE_POOL_PROJECT_NAME",),
    ),
    Site(
        "utils/workspace/locate.yml",
        "sql/workspace/runner.sql.j2",
        ("semaphore_workspace_alias", "SEMAPHORE_PROVISION_PROJECT_NAME"),
    ),
    Site(
        "utils/workspace/runner.yml",
        "sql/workspace/runner.sql.j2",
        ("semaphore_workspace_alias", RUNNER_TOKEN),
    ),
)


def load(path):
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def runner_token(value):
    """
    Args:
        value: the runner token as the token file holds it.

    Returns:
        The ``slurp`` result ``runner.yml`` reads the token from.
    """
    return {"content": base64.b64encode(value.encode()).decode()}


def sources():
    """
    Returns:
        The variables the render sites read, each as its source yields it:
        the declarations of ``vars/main.yml`` and ``group_vars``, the username
        of ``meta/users.yml``, a token shaped like the mint query builds it and
        a runner token shaped like the ``password`` lookup of ``prepare.yml``
        writes it.
    """
    general = load(GENERAL)
    users = load_yaml_str(read_text(str(ROLE / ROLE_FILE_META_USERS)))
    return {
        **load(ROLE / ROLE_FILE_VARS_MAIN),
        "SOFTWARE_NAME": general["SOFTWARE_NAME"],
        "SOFTWARE_DOMAIN": general["SOFTWARE_DOMAIN"],
        "SEMAPHORE_ADMIN_USERNAME": users["breakglass-admin"]["username"],
        "SEMAPHORE_DNS_FLAVOR": "cloudflare",
        "SEMAPHORE_RUNNER_ROWS": [],
        "WORKSPACE": str(uuid.uuid4()),
        "WORKSPACE_ACTION": "apply",
        "semaphore_workspace_alias": trust_as_template(
            "{{ SEMAPHORE_WORKSPACE_ALIAS }}"
        ),
        "semaphore_workspace_applied": {"result": {"project_id": 7}},
        "semaphore_project_token": (uuid.uuid4().hex + uuid.uuid4().hex)[:44],
        RUNNER_TOKEN: runner_token(
            "".join(
                secrets.choice(string.ascii_letters + string.digits) for _ in range(48)
            )
        ),
    }


def steps(tasks, inherited=None):
    """
    Args:
        tasks: parsed tasks.
        inherited: the vars of the enclosing blocks.

    Yields:
        ``(task, vars)`` of every leaf task in run order, blocks unfolded.
    """
    for task in tasks or []:
        scope = {**(inherited or {}), **(task.get("vars") or {})}
        if any(key in task for key in BLOCK_KEYS):
            for key in BLOCK_KEYS:
                yield from steps(task.get(key), scope)
        else:
            yield task, scope


def unchecked(tasks):
    """
    Args:
        tasks: parsed tasks.

    Returns:
        A copy without any assert task.
    """
    kept = []
    for task in copy.deepcopy(tasks):
        if ASSERT in task:
            continue
        for key in BLOCK_KEYS:
            if key in task:
                task[key] = unchecked(task[key])
        kept.append(task)
    return kept


def render_site(site, values, tasks=None, source=None):
    """
    Args:
        site: the task file and the template it renders.
        values: variables over those of :func:`sources`.
        tasks: the parsed task file, the real one when None.
        source: the template text, that of ``site.template`` when None.

    Returns:
        ``(refused, sql)``: every assert clause before the render that fails,
        and the query the render task hands psql, None when a clause fails.
    """
    if tasks is None:
        tasks = load(ROLE / "tasks" / site.tasks)
    flat = list(steps(tasks))
    index = next(
        i
        for i, (task, _) in enumerate(flat)
        if site.template in str(task.get("ansible.builtin.command", {}).get("stdin"))
    )
    engine = Templar(
        loader=DataLoader(), variables={**sources(), **flat[index][1], **values}
    )
    refused = [
        clause
        for task, _ in flat[:index]
        if ASSERT in task
        for clause in task[ASSERT]["that"]
        if not engine.evaluate_conditional(clause)
    ]
    if refused:
        return refused, None
    if source is None:
        source = read_text(str(ROLE / "templates" / site.template))
    return refused, engine.template(trust_as_template(source))


def revoke_findings(tasks):
    """
    Args:
        tasks: ``tasks/utils/admin.yml``.

    Returns:
        One message unless the check of the minted token runs inside the block
        whose ``always`` revokes it, so a refused token is still revoked.
    """
    for task in tasks:
        if REVOKE.template in str(task.get("always")) and any(
            TOKEN_CHECK in str(step.get(ASSERT)) for step, _ in steps(task["block"])
        ):
            return []
    return ["the token check runs outside the block whose always revokes the token"]


def workspace_clause(path):
    """
    Args:
        path: ``tasks/workspace.yml`` or ``tasks/workspace_stop.yml``.

    Returns:
        The assert clause that checks ``WORKSPACE``.
    """
    return next(
        entry
        for task, _ in steps(load(path))
        if ASSERT in task
        for entry in task[ASSERT]["that"]
        if str(entry).startswith("WORKSPACE is match")
    )


def workspace_refusals(clause, value):
    """
    Args:
        clause: see :func:`workspace_clause`.
        value: the ``WORKSPACE`` survey value.

    Returns:
        The clause when it refuses the value, else nothing.
    """
    engine = Templar(loader=DataLoader(), variables={"WORKSPACE": value})
    return [] if engine.evaluate_conditional(clause) else [clause]


def hostile(name, value):
    return {name: runner_token(value) if name == RUNNER_TOKEN else value}


def breakouts(sql):
    """
    Args:
        sql: a rendered query as psql reads it.

    Returns:
        Every line that starts a psql meta-command other than a ``\\set`` of
        one quoted value, and every ``\\set`` whose value leaves its quotes
        or never closes them, read the way psql lexes a quoted argument.
    """
    findings = []
    for line in sql.splitlines():
        if not line.startswith("\\"):
            continue
        if not line.startswith(SET):
            findings.append(line)
            continue
        quoted = escaped = False
        for char in line[len(SET) :]:
            if escaped:
                escaped = False
            elif quoted and char == "\\":
                escaped = True
            elif char == "'":
                quoted = not quoted
            elif char == "\\":
                findings.append(line)
                break
        else:
            if quoted:
                findings.append(line)
    return findings


class TestPsqlVariables(unittest.TestCase):
    def test_the_values_of_their_sources_pass_and_stay_inside_their_quotes(self):
        for site in SITES:
            with self.subTest(site):
                refused, sql = render_site(site, {})
                self.assertEqual(refused, [])
                self.assertEqual(breakouts(sql), [])

    def test_every_render_refuses_a_backslash_and_a_newline(self):
        for site in SITES:
            for name in site.inputs:
                for label, value in HOSTILE.items():
                    with self.subTest(site=site.tasks, name=name, value=label):
                        refused, sql = render_site(site, hostile(name, value))
                        self.assertNotEqual(refused, [])
                        self.assertIsNone(sql)

    def test_a_valid_value_with_a_trailing_newline_is_refused(self):
        engine = Templar(loader=DataLoader(), variables=sources())
        for site in SITES:
            for name in site.inputs:
                if name == RUNNER_TOKEN:
                    continue
                value = f"{engine.template(trust_as_template(f'{{{{ {name} }}}}'))}\n"
                with self.subTest(site=site.tasks, name=name):
                    refused, _ = render_site(site, {name: value})
                    self.assertNotEqual(refused, [])

    def test_every_render_refuses_a_character_outside_its_allowlist(self):
        for site in SITES:
            for name in site.inputs:
                with self.subTest(site=site.tasks, name=name):
                    refused, _ = render_site(site, hostile(name, OUTSIDE))
                    self.assertNotEqual(refused, [])

    def test_the_revoke_stays_inside_its_quotes_for_any_token(self):
        tasks = unchecked(load(ROLE / "tasks" / REVOKE.tasks))
        for label, value in HOSTILE.items():
            with self.subTest(value=label):
                refused, sql = render_site(
                    REVOKE, hostile(*REVOKE.inputs, value), tasks
                )
                self.assertEqual(refused, [])
                self.assertEqual(breakouts(sql), [])

    def test_negative_control_a_revoke_that_sets_the_quoted_token_breaks_out(self):
        tasks = unchecked(load(ROLE / "tasks" / REVOKE.tasks))
        for label, value in HOSTILE.items():
            with self.subTest(value=label):
                _, sql = render_site(
                    REVOKE, hostile(*REVOKE.inputs, value), tasks, QUOTED_REVOKE
                )
                self.assertNotEqual(breakouts(sql), [])

    def test_a_refused_token_is_still_revoked(self):
        self.assertEqual(revoke_findings(load(ROLE / "tasks" / REVOKE.tasks)), [])

    def test_negative_control_a_token_check_before_the_block_is_reported(self):
        tasks = load(ROLE / "tasks" / REVOKE.tasks)
        guarded = next(t for t in tasks if "always" in t)
        check = next(t for t in guarded["block"] if TOKEN_CHECK in str(t.get(ASSERT)))
        guarded["block"].remove(check)
        tasks.insert(tasks.index(guarded), check)
        self.assertEqual(
            revoke_findings(tasks),
            ["the token check runs outside the block whose always revokes the token"],
        )

    def test_the_workspace_entry_refuses_a_uuid_with_a_trailing_newline(self):
        workspace = str(uuid.uuid4())
        for name in ("workspace.yml", "workspace_stop.yml"):
            clause = workspace_clause(ROLE / "tasks" / name)
            with self.subTest(name):
                self.assertEqual(workspace_refusals(clause, workspace), [])
                self.assertNotEqual(workspace_refusals(clause, f"{workspace}\n"), [])

    def test_negative_control_a_dollar_anchor_lets_the_trailing_newline_through(self):
        workspace = str(uuid.uuid4())
        clause = workspace_clause(ROLE / "tasks" / "workspace.yml")
        planted = trust_as_template(clause.replace("\\\\Z'", "$'"))
        self.assertNotEqual(planted, clause)
        self.assertEqual(workspace_refusals(planted, f"{workspace}\n"), [])

    def test_negative_control_without_its_check_each_value_breaks_out(self):
        for site in SITES:
            if site == REVOKE:
                continue
            tasks = unchecked(load(ROLE / "tasks" / site.tasks))
            for name in site.inputs:
                for label, value in HOSTILE.items():
                    with self.subTest(site=site.tasks, name=name, value=label):
                        refused, sql = render_site(site, hostile(name, value), tasks)
                        self.assertEqual(refused, [])
                        self.assertNotEqual(breakouts(sql), [])


if __name__ == "__main__":
    unittest.main()
