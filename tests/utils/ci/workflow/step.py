from __future__ import annotations

from typing import TYPE_CHECKING, Any

from tests.utils.ci.workflow.expression import render

if TYPE_CHECKING:
    from collections.abc import Mapping


def steps_running(job: Mapping[str, Any], script: str) -> list[dict[str, Any]]:
    """
    Args:
        job: one job of a parsed workflow.
        script: text the ``run`` block holds.

    Returns:
        The matching steps in the order of the job.
    """
    return [step for step in job["steps"] if script in str(step.get("run", ""))]


def environment(
    context: Mapping[str, Any], *scopes: Mapping[str, Any]
) -> dict[str, str]:
    """
    Args:
        context: the contexts the values may name.
        scopes: the workflow, its job and its step, outermost first.

    Returns:
        The variables the step sees, rendered like GitHub renders them: an
        inner scope wins and may read the outer ones through ``env``.
    """
    env: dict[str, str] = {}
    for scope in scopes:
        seen = {**context, "env": dict(env)}
        for name, value in (scope.get("env") or {}).items():
            env[name] = render(str(value), seen)
    return env
