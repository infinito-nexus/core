from __future__ import annotations

import copy

from ._spec_secrets_wiring import (
    HELPER_CALL,
    PARALLEL_SCRUB,
    PATH_FACT,
    PRUNE_ARGV,
    RUNS_FACT,
    SECRETS_DIR,
    SECRETS_PATH,
    SECRETS_TASKS,
    SERIAL_SCRUB,
    STALE_DIR,
    SWEEP,
    TEMPLATE_EXISTS,
    command_argv,
    holds,
    prune_violations,
    render,
    role_tasks,
)

COLLECT = "04_collect.yml"
INCLUDE = "ansible.builtin.include_tasks"
SERIAL_ONLY = "not (_playwright_dispatch | bool)"
MOUNT_CONDITION = (
    "'/.cid'] if (_playwright_secrets_template_stat.stat.exists | bool) else [])"
)
STAGED_REPORTS = (
    "(([_playwright_spec_secrets_path, 'reports'] | path_join)"
    " if (_playwright_secrets_template_stat.stat.exists | bool)"
    " else _playwright_pass_reports_dir)"
)
MASKER_TAIL = "(['--'] + TEST_E2E_PLAYWRIGHT_ARGUMENTS)"
OWN_COMMAND = "(['/bin/bash', '-lc', TEST_E2E_PLAYWRIGHT_COMMAND])"
UNCHECKED_ARGV = (
    "{{ ['python3', TEST_E2E_PLAYWRIGHT_TOOLS_DIR ~ '/spec_secrets.py', 'arguments'] }}"
)
_LOOPED = "{{ " + RUNS_FACT + " }}"
_PARALLEL_CHECKS = {
    "reaped": lambda t: t["name"].startswith("🧹 Remove any"),
    "scrubs": lambda t: (
        t.get("ansible.builtin.command", {}).get("argv") == PARALLEL_SCRUB
        and t.get("loop") == _LOOPED
    ),
    "removed": lambda t: (
        t.get("ansible.builtin.file") == SWEEP and t.get("loop") == _LOOPED
    ),
    "note": lambda t: "_playwright_unmasked" in t.get("ansible.builtin.set_fact", {}),
    "report": lambda t: t.get(INCLUDE) == COLLECT,
    "fail": lambda t: (
        "ansible.builtin.fail" in t and "_playwright_unmasked" in str(t.get("when"))
    ),
}


def modules(tasks: list[dict]) -> list[str]:
    """Name the module of each task.

    Args:
        tasks: parsed tasks.

    Returns:
        Each task's ``ansible.*`` key.
    """
    return [next(key for key in task if key.startswith("ansible.")) for task in tasks]


def serial_pass(run_pass: list[dict]) -> tuple[dict, dict]:
    """Find the serial pass and its run block.

    Args:
        run_pass: the parsed ``03_run_pass.yml``.

    Returns:
        The serial pass and the block that runs and masks inside it.
    """
    outer = next(t for t in run_pass if t["name"].startswith("🏃"))
    return outer, outer["block"][0]


def _serial_order_problems(outer: dict, serial: dict) -> list[str]:
    """
    Args:
        outer: the serial pass.
        serial: the block that runs and masks inside it.

    Returns:
        One message per way the serial run fails to write the secrets first and
        archive last.
    """
    problems = []
    first = serial["block"][0]
    if (first.get(INCLUDE), first.get("when")) != (SECRETS_TASKS, TEMPLATE_EXISTS):
        problems.append("the serial run writes no secrets before its run")
    early = any(t.get(INCLUDE) == COLLECT for t in serial["block"])
    later = outer["block"][1:2]
    archive = later[0] if later else {}
    if early or (archive.get(INCLUDE), outer.get("when")) != (COLLECT, SERIAL_ONLY):
        problems.append("the serial run archives its reports before they are masked")
    return problems


def _serial_guard_problems(guard: dict) -> list[str]:
    """
    Args:
        guard: the cleanup block of the serial ``always`` section.

    Returns:
        One message per wrong decision on whether the serial cleanup runs.
    """
    problems = []
    for exists, facts, expected in (
        (True, {PATH_FACT: SECRETS_DIR}, True),
        (True, {}, False),
        (True, {PATH_FACT: ""}, False),
        (False, {PATH_FACT: STALE_DIR}, False),
    ):
        stat = {"stat": {"exists": exists}}
        if holds(guard["when"], _playwright_secrets_template_stat=stat, **facts) != (
            expected
        ):
            problems.append(f"the serial cleanup runs {not expected} for {facts}")
    return problems


def _serial_block_problems(block: list[dict]) -> list[str]:
    """
    Args:
        block: the scrub, removal and fail tasks of the cleanup block.

    Returns:
        One message per broken expectation.
    """
    problems = []
    scrub, removal, fail = block
    if scrub["ansible.builtin.command"].get("argv") != SERIAL_SCRUB:
        problems.append(
            "the serial scrub does not remove the container and mask the reports"
        )
    if scrub.get("ignore_errors") is not True or "when" in removal:
        problems.append("a failed serial masking skips the removal")
    if removal["ansible.builtin.file"] != {"path": SECRETS_PATH, "state": "absent"}:
        problems.append("the serial run removes another directory")
    registered = str(scrub.get("register"))
    states = [{registered: {"failed": failed}} for failed in (True, False)]
    if [holds(fail.get("when", "false"), **state) for state in states] != [True, False]:
        problems.append("a failed serial masking does not fail the pass")
    return problems


def serial_violations(run_pass: list[dict]) -> list[str]:
    """Check the serial pass: run, settle the reports, remove, fail, archive.

    Args:
        run_pass: the parsed ``03_run_pass.yml``.

    Returns:
        One message per broken expectation.
    """
    outer, serial = serial_pass(run_pass)
    problems = _serial_order_problems(outer, serial)
    guards = [task for task in serial.get("always", []) if "block" in task]
    if len(guards) != 1:
        return [*problems, "the serial run removes no secrets in its always section"]
    problems.extend(_serial_guard_problems(guards[0]))
    block = guards[0]["block"]
    if modules(block) != [
        "ansible.builtin.command",
        "ansible.builtin.file",
        "ansible.builtin.fail",
    ]:
        return [*problems, "the serial run does not mask, remove and then fail"]
    return [*problems, *_serial_block_problems(block)]


def _noted_facts(
    always: list[dict], at: dict[str, int], failed: set[str], runs: tuple
) -> dict:
    """
    Args:
        always: the ``always`` section of the staging block.
        at: the index of each task by its role.
        failed: which of ``scrubs`` and ``removed`` failed for the first run.
        runs: the run and report paths of both runs.

    Returns:
        Each fact the parallel run notes, rendered, by name.
    """
    results = {
        str(always[at[kind]].get("register")): {
            "results": [
                {
                    "failed": kind in failed and run is runs[0],
                    "playwright_spec_secrets_run": run,
                }
                for run in runs
            ]
        }
        for kind in ("scrubs", "removed")
    }
    noted = always[at["note"]]["ansible.builtin.set_fact"]
    return {name: render(text, **results) for name, text in noted.items()}


def outcome(always: list[dict], at: dict[str, int], failed: set[str]) -> list[str]:
    """Render what the parallel run does when the first of two runs fails.

    Args:
        always: the ``always`` section of the staging block.
        at: the index of each task by its role.
        failed: which of ``scrubs`` and ``removed`` failed for the first run.

    Returns:
        One message per wrong decision.
    """
    one, two = ["/run/1", "/reports/1"], ["/run/2", "/reports/2"]
    found = _noted_facts(always, at, failed, (one, two))
    problems = []
    if holds(always[at["fail"]].get("when", "false"), **found) != bool(failed):
        problems.append(f"a parallel run with {sorted(failed)} failed does not fail")
    for kind, name, path in (
        ("scrubs", "_playwright_unmasked", one[1]),
        ("removed", "_playwright_unremoved", one[0]),
    ):
        if found.get(name) != ([path] if kind in failed else []):
            problems.append(f"a failed {kind} names {found.get(name)}")
    archived = [
        holds(
            always[at["report"]].get("when", "true"),
            _playwright_run={},
            _playwright_pass_reports_dir=run[1],
            **found,
        )
        for run in (one, two)
    ]
    if archived != ["scrubs" not in failed, True]:
        problems.append(
            f"a parallel run with {sorted(failed)} failed archives {archived}"
        )
    return problems


def _parallel_positions(always: list[dict]) -> dict[str, int]:
    """
    Args:
        always: the ``always`` section of the staging block.

    Returns:
        The index of each cleanup task by its role, ``-1`` when absent or
        repeated.
    """
    at = {}
    for role, check in _PARALLEL_CHECKS.items():
        found = [i for i, task in enumerate(always) if check(task)]
        at[role] = found[0] if len(found) == 1 else -1
    return at


def _parallel_always_problems(always: list[dict], at: dict[str, int]) -> list[str]:
    """
    Args:
        always: the ``always`` section of the staging block.
        at: the index of each task by its role.

    Returns:
        One message per broken expectation of the parallel cleanup's error
        handling and failure placement.
    """
    problems = []
    if always[at["scrubs"]].get("ignore_errors") is not True:
        problems.append("a failed masking skips the parallel run's removal and reports")
    if always[at["removed"]].get("ignore_errors") is not True:
        problems.append("a failed removal skips the parallel run's reports")
    for failed in (set(), {"scrubs"}, {"removed"}):
        problems.extend(outcome(always, at, failed))
    if at["fail"] == len(always) - 1 or not always[at["fail"] + 1]["name"].startswith(
        "🛑"
    ):
        problems.append("the masking failure lands after the scheduler failure")
    return problems


def parallel_violations(parallel: list[dict], orchestrate: list[dict]) -> list[str]:
    """Check the parallel run: settle after the containers, remove, note, fail.

    Args:
        parallel: the parsed ``01_setup/parallel.yml``.
        orchestrate: the parsed ``01_setup/orchestrate.yml``.

    Returns:
        One message per broken expectation.
    """
    problems = []
    start = next(t for t in parallel if t["name"].startswith("📝 Start"))
    if start["ansible.builtin.set_fact"].get(RUNS_FACT) != []:
        problems.append("the parallel run does not start with an empty scrub list")
    always = next(t for t in parallel if t["name"].startswith("📦")).get("always", [])
    at = _parallel_positions(always)
    if -1 in (at["reaped"], at["removed"], at["note"], at["fail"]):
        return [*problems, "the parallel run removes no secrets after its containers"]
    if list(at.values()) != sorted(at.values()) or -1 in at.values():
        return [
            *problems,
            "the parallel run does not mask its files after its containers",
        ]
    return [
        *problems,
        *_parallel_always_problems(always, at),
        *prune_violations(orchestrate),
    ]


def queue_violations(queued: list[dict]) -> list[str]:
    """Check that a job falling back to the serial runner creates no directory.

    Args:
        queued: the parsed ``03_run_pass/queue.yml``.

    Returns:
        One message per probe outcome the include decides wrongly.
    """
    include, job = queued[0], next(t for t in queued if t["name"].startswith("📮"))
    if include.get(INCLUDE) != SECRETS_TASKS:
        return ["a queued run writes no secrets before its run"]
    stat = {"stat": {"exists": True}}
    problems = []
    for probe, expected in (
        ({"skipped": True}, True),
        ({"rc": 0}, True),
        ({"rc": 1}, False),
    ):
        created = holds(
            include.get("when", "true"),
            _playwright_secrets_template_stat=stat,
            _playwright_probe=probe,
        )
        if created != expected or created != holds(
            job.get("when", "true"), _playwright_probe=probe
        ):
            problems.append(f"a probe of {probe} creates {created} without its job")
    return problems


def _prune_task(orchestrate: list[dict]) -> dict:
    return next(t for t in orchestrate if command_argv(t) == PRUNE_ARGV)


def _mutate_archive(always: list[dict]) -> None:
    report = next(t for t in always if t.get(INCLUDE) == COLLECT)
    report["when"] = report["when"][:1]


def _mutate_early(orchestrate: list[dict]) -> None:
    at = next(i for i, t in enumerate(orchestrate) if command_argv(t) == PRUNE_ARGV)
    orchestrate.insert(0, orchestrate.pop(at))


def _mutate_unguarded(orchestrate: list[dict]) -> None:
    _prune_task(orchestrate)["changed_when"] = (
        "'removed:' in _playwright_spec_secrets_pruned.stdout"
    )


def _mutate_prune(orchestrate: list[dict]) -> None:
    orchestrate[:] = [t for t in orchestrate if command_argv(t) != PRUNE_ARGV]


_PARALLEL_MUTATIONS = {
    "drop": lambda always, at, _orchestrate: always.pop(at + 1),
    "late": lambda always, at, _orchestrate: always.insert(at + 2, always.pop(at)),
    "strict": lambda always, at, _orchestrate: always[at].pop("ignore_errors"),
    "sweep": lambda always, at, _orchestrate: always[at + 1].pop("ignore_errors"),
    "silent": lambda always, at, _orchestrate: always[at + 2][
        "ansible.builtin.set_fact"
    ].update(_playwright_unmasked="{{ [] }}"),
    "archive": lambda always, _at, _orchestrate: _mutate_archive(always),
    "early": lambda _always, _at, orchestrate: _mutate_early(orchestrate),
    "unisolated": lambda _always, _at, orchestrate: _prune_task(orchestrate)[
        "ansible.builtin.command"
    ]["argv"].remove("-I"),
    "unguarded": lambda _always, _at, orchestrate: _mutate_unguarded(orchestrate),
    "prune": lambda _always, _at, orchestrate: _mutate_prune(orchestrate),
}


def parallel_mutated(mutation: str) -> list[str]:
    """Break one piece of the parallel cleanup and check it.

    Args:
        mutation: which piece to break.

    Returns:
        The violations found.
    """
    parallel = copy.deepcopy(role_tasks("01_setup/parallel.yml"))
    orchestrate = copy.deepcopy(role_tasks("01_setup/orchestrate.yml"))
    always = next(t for t in parallel if t["name"].startswith("📦"))["always"]
    at = next(i for i, t in enumerate(always) if t["name"].startswith("🫥"))
    _PARALLEL_MUTATIONS[mutation](always, at, orchestrate)
    return parallel_violations(parallel, orchestrate)


def _hand(tasks: list[dict]) -> dict:
    return tasks[9]["ansible.builtin.copy"]


def _mutate_salt(tasks: list[dict]) -> None:
    _hand(tasks)["content"] = _hand(tasks)["content"].split("\n", 1)[1]


def _mutate_stdin(tasks: list[dict]) -> None:
    tasks[10]["ansible.builtin.command"]["stdin"] = _hand(tasks).pop("content")


LAYOUT_MUTATIONS = {
    "reset": lambda tasks: tasks[0].update(
        {"ansible.builtin.set_fact": {"unrelated": ""}}
    ),
    "keep": lambda tasks: tasks[8]["ansible.builtin.assert"].update(that=["true"]),
    "salt": _mutate_salt,
    "diff": lambda tasks: tasks[9].pop("diff"),
    "remote_tmp": lambda tasks: tasks[9]["vars"].pop("ansible_remote_tmp"),
    "no_log": lambda tasks: tasks[10].update(no_log=True),
    "stdin": _mutate_stdin,
    "runs": lambda tasks: tasks[7]["ansible.builtin.set_fact"].update(
        {RUNS_FACT: "{{ [] }}"}
    ),
    "serial": lambda tasks: tasks[7].pop("when"),
    "check": lambda tasks: tasks[4]["ansible.builtin.command"].update(
        argv=UNCHECKED_ARGV
    ),
    "login": lambda tasks: tasks[5].pop("become"),
    "ship": lambda tasks: tasks[3]["ansible.builtin.copy"].update(src=HELPER_CALL),
}
