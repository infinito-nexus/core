from __future__ import annotations

import time
from typing import NamedTuple
from urllib.parse import quote

from cli.contributing.update.apps.api import Setup, clock, epoch, get, items
from cli.contributing.update.apps.keys import app_id
from cli.contributing.update.apps.spec import (
    ADMIN_ROLE_ID,
    APPS,
    DEPENDABOT_SLUG,
    INSTALLATION_TOKEN_SECONDS,
    KEY_HOMES,
    KEYS_DELETED_VARIABLE,
    MAIN_BRANCH,
    MAIN_RULESET,
    TRANSLATE_NAMES,
    UPDATE_PREFIXES,
    UPDATE_REFS,
    UPDATE_RULES,
    UPDATER_ENVIRONMENT,
    UPDATER_NAMES,
    AppSpec,
)


def environment_names(setup: Setup) -> list[str]:
    path = f"repos/{setup.repo}/environments?per_page=100"
    return [env["name"] for env in items(setup, path, ".environments[]") or []]


def environment_path(setup: Setup, env: str) -> str:
    return f"repos/{setup.repo}/environments/{quote(env, safe='')}"


def environment_policies(setup: Setup, env: str) -> list[str] | None:
    if env not in environment_names(setup):
        return None
    path = f"{environment_path(setup, env)}/deployment-branch-policies?per_page=100"
    found = items(setup, path, ".branch_policies[]") or []
    return [f"{p['type']}:{p['name']}" for p in found]


def environment_problem(setup: Setup, env: str) -> str | None:
    policies = environment_policies(setup, env)
    if policies is None:
        return "missing"
    if policies != [f"branch:{MAIN_BRANCH}"]:
        return f"allows {', '.join(policies) or 'every branch'}, not only {MAIN_BRANCH}"
    return None


def secret_stamps(setup: Setup, env: str | None) -> dict[str, str]:
    """
    Args:
        setup: the run's state.
        env: the environment, ``None`` for the repository secrets.

    Returns:
        every secret's name mapped to its ``updated_at``; values stay unread.
    """
    scope = (
        f"{environment_path(setup, env)}/secrets"
        if env
        else f"repos/{setup.repo}/actions/secrets"
    )
    found = items(setup, f"{scope}?per_page=100", ".secrets[]")
    return {secret["name"]: secret["updated_at"] for secret in found or []}


def missing_secrets(setup: Setup, role: str) -> str | None:
    spec = APPS[role]
    present = secret_stamps(setup, spec.environment)
    missing = [name for name in spec.names if name not in present]
    return f"missing {', '.join(missing)}" if missing else None


def updater_secrets_problem(setup: Setup) -> str | None:
    if setup.rotate:
        return "rotation requested with --rotate-updater"
    return missing_secrets(setup, "updater")


def where(name: str, env: str | None) -> str:
    return f"{name} in environment {env}" if env else f"repository secret {name}"


def stray_copies(setup: Setup) -> list[tuple[str, str | None]]:
    found: list[tuple[str, str | None]] = [
        (name, None)
        for name in secret_stamps(setup, None)
        if name.startswith(tuple(KEY_HOMES))
    ]
    for env in environment_names(setup):
        found += [
            (name, env)
            for name in secret_stamps(setup, env)
            if any(name.startswith(p) and env != home for p, home in KEY_HOMES.items())
        ]
    return found


def stray_problem(setup: Setup) -> str | None:
    found = stray_copies(setup)
    return ", ".join(where(name, env) for name, env in found) or None


def installations(setup: Setup) -> dict[str, dict]:
    path = f"orgs/{setup.org}/installations?per_page=100"
    return {
        inst["app_slug"]: inst for inst in items(setup, path, ".installations[]") or []
    }


def installation_problem(slug: str, spec: AppSpec, inst: dict | None) -> str | None:
    if inst is None:
        return f"{slug} is not installed"
    if inst.get("repository_selection") != "selected":
        return f"{slug} is installed on every repository"
    granted = inst.get("permissions") or {}
    weak = [p for p in spec.permissions if granted.get(p) != "write"]
    if weak:
        return f"{slug} lacks write access to {', '.join(weak)}"
    return None


def installations_problem(setup: Setup) -> str | None:
    found = installations(setup)
    problems = [
        installation_problem(setup.slugs[role], spec, found.get(setup.slugs[role]))
        for role, spec in APPS.items()
    ]
    return "; ".join(p for p in problems if p) or None


def coverage_problem(setup: Setup) -> str | None:
    unproven = [slug for slug in setup.slugs.values() if slug not in setup.proven]
    if unproven:
        return (
            f"installation coverage unproven: run the key step ({', '.join(unproven)})"
        )
    return None


def rulesets(setup: Setup) -> list[dict]:
    listing = items(setup, f"repos/{setup.repo}/rulesets?per_page=100", ".[]") or []
    details = [get(setup, f"repos/{setup.repo}/rulesets/{r['id']}") for r in listing]
    return [detail for detail in details if detail]


def bypass(ruleset: dict) -> dict[tuple[str, int | None], str]:
    return {
        (actor["actor_type"], actor["actor_id"]): actor["bypass_mode"]
        for actor in ruleset.get("bypass_actors") or []
    }


def may_exclude_update_branches(pattern: str) -> bool:
    if pattern == "~DEFAULT_BRANCH":
        return False
    head = pattern.removeprefix("refs/heads/").split("/", maxsplit=1)[0]
    return (
        not pattern.startswith("refs/heads/")
        or head in {prefix.rstrip("/") for prefix in UPDATE_PREFIXES}
        or any(char in head for char in "*?[")
    )


def guards_update_branches(ruleset: dict) -> bool:
    refs = ruleset.get("conditions", {}).get("ref_name", {})
    types = {rule["type"] for rule in ruleset.get("rules", [])}
    return (
        ruleset.get("enforcement") == "active"
        and ruleset.get("target") == "branch"
        and set(refs.get("include", [])) >= UPDATE_REFS
        and not any(may_exclude_update_branches(p) for p in refs.get("exclude", []))
        and types >= UPDATE_RULES
    )


def update_ruleset(setup: Setup) -> dict | None:
    return next((r for r in rulesets(setup) if guards_update_branches(r)), None)


def update_ruleset_problem(setup: Setup) -> str | None:
    ruleset = update_ruleset(setup)
    if ruleset is None:
        return (
            "no active ruleset restricts creation, updates and deletion of every "
            "update/** and dependabot/** branch without excluding any"
        )
    updater = app_id(setup, setup.slugs["updater"])
    expected = {
        (("Integration", updater), "always"),
        (("Integration", app_id(setup, DEPENDABOT_SLUG)), "always"),
        (("RepositoryRole", ADMIN_ROLE_ID), "always"),
    }
    if updater is None or set(bypass(ruleset).items()) != expected:
        return (
            f"the bypass list of ruleset {ruleset['name']} is not exactly the admin "
            f"role, Dependabot and {setup.slugs['updater']}, each 'Always allow'"
        )
    return None


class KeyAge(NamedTuple):
    stored: float | None
    translate: float | None
    deleted: float | None


def key_age(setup: Setup) -> KeyAge:
    """
    Args:
        setup: the run's state.

    Returns:
        when the updater key and the translation key were stored, and when
        the operator confirmed the older updater keys deleted, as epoch seconds.
    """
    path = f"{environment_path(setup, UPDATER_ENVIRONMENT)}/variables"
    mark = get(setup, f"{path}/{KEYS_DELETED_VARIABLE}") or {}
    stamps = (
        secret_stamps(setup, UPDATER_ENVIRONMENT).get(UPDATER_NAMES[1]),
        secret_stamps(setup, None).get(TRANSLATE_NAMES[1]),
        mark.get("updated_at"),
    )
    return KeyAge(*(epoch(s) if s else None for s in stamps))


def predates_translation(age: KeyAge) -> bool:
    return None not in (age.stored, age.translate) and age.stored <= age.translate


def key_ready_at(setup: Setup) -> float | None:
    deleted = key_age(setup).deleted
    return deleted + INSTALLATION_TOKEN_SECONDS if deleted is not None else None


def key_age_problem(setup: Setup) -> str | None:
    age = key_age(setup)
    if age.stored is None:
        return f"{UPDATER_NAMES[1]} is missing in environment {UPDATER_ENVIRONMENT}"
    if predates_translation(age):
        return "the updater key predates the translation App, pull requests could read it: rotate it"
    if age.deleted is None or age.deleted < age.stored:
        return "nobody confirmed the older updater keys deleted"
    ready = age.deleted + INSTALLATION_TOKEN_SECONDS
    if ready > time.time():
        return f"tokens of the old updater keys stay valid until {clock(ready)}"
    return None


def update_branches(setup: Setup) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for prefix in UPDATE_PREFIXES:
        path = f"repos/{setup.repo}/git/matching-refs/heads/{prefix}"
        refs = items(setup, path, ".[]") or []
        found += [
            (r["ref"].removeprefix("refs/heads/"), r["object"]["sha"]) for r in refs
        ]
    return found


def push_time(setup: Setup, branch: str, sha: str) -> float:
    """
    Args:
        setup: the run's state.
        branch: the branch whose head was pushed.
        sha: its current head.

    Returns:
        when GitHub recorded the newest push of *sha* to *branch*, or 0.0 when
        the activity log holds none, which counts as stale.
    """
    ref = quote(f"refs/heads/{branch}")
    path = f"repos/{setup.repo}/activity?ref={ref}&per_page=100"
    events = items(setup, path, ".[]") or []
    pushed = [epoch(e["timestamp"]) for e in events if e.get("after") == sha]
    return max(pushed, default=0.0)


def stale_cutoff(setup: Setup) -> float | None:
    """
    Args:
        setup: the run's state.

    Returns:
        the later of the moment the old updater keys' tokens expired and the
        last change of the update-branch ruleset, as epoch seconds; ``None``
        while either is unknown.
    """
    ready = key_ready_at(setup)
    ruleset = update_ruleset(setup)
    changed = ruleset.get("updated_at") if ruleset else None
    if ready is None or changed is None:
        return None
    return max(ready, epoch(changed))


def cutoff_gap(setup: Setup) -> str:
    if key_ready_at(setup) is None:
        return "waits for prerequisite 3"
    ruleset = update_ruleset(setup)
    if ruleset is None:
        return "waits for prerequisite 1"
    return f"ruleset {ruleset['name']} reports no updated_at, so its last change is unknown"


def stale_branches(setup: Setup, cutoff: float) -> list[tuple[str, str]]:
    return [
        (branch, sha)
        for branch, sha in update_branches(setup)
        if push_time(setup, branch, sha) < cutoff
    ]


def stale_problem(setup: Setup) -> str | None:
    cutoff = stale_cutoff(setup)
    if cutoff is None:
        return cutoff_gap(setup)
    stale = stale_branches(setup, cutoff)
    if stale:
        return f"{len(stale)} branch(es) carry a head from before {clock(cutoff)}"
    return None


class MainBypass(NamedTuple):
    ruleset: dict | None
    banned: list[str]
    merge_ready: bool


def is_admin(actor: tuple[str, int | None]) -> bool:
    return actor[0] == "OrganizationAdmin" or actor == ("RepositoryRole", ADMIN_ROLE_ID)


def main_bypass(setup: Setup) -> MainBypass:
    ruleset = next((r for r in rulesets(setup) if r.get("name") == MAIN_RULESET), None)
    actors = bypass(ruleset) if ruleset else {}
    merge = ("Integration", app_id(setup, setup.slugs["merge"]))
    known = {
        ("Integration", app_id(setup, setup.slugs[role])): setup.slugs[role]
        for role in ("updater", "translate")
    }
    banned = [
        known.get(actor, f"{actor[0]} {actor[1]}")
        for actor in actors
        if not is_admin(actor) and actor != merge
    ]
    ready = merge[1] is not None and actors.get(merge) == "pull_request"
    return MainBypass(ruleset, banned, ready)


def main_bypass_problem(setup: Setup) -> str | None:
    state = main_bypass(setup)
    if state.ruleset is None:
        return f"no ruleset named {MAIN_RULESET}"
    if state.banned:
        return f"⚠️ {', '.join(state.banned)} must leave the {MAIN_RULESET} bypass list"
    if not state.merge_ready:
        return f"{setup.slugs['merge']} is not on it with 'For pull requests only'"
    return None
