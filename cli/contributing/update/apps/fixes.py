from __future__ import annotations

import time
from urllib.parse import quote

from cli.contributing.update.apps.api import Setup, clock, get, items, write
from cli.contributing.update.apps.checks import (
    environment_path,
    environment_policies,
    environment_problem,
    installation_problem,
    installations,
    key_age,
    key_ready_at,
    main_bypass,
    missing_secrets,
    predates_translation,
    stale_branches,
    stale_cutoff,
    stale_problem,
    stray_copies,
    update_ruleset,
    update_ruleset_problem,
    where,
)
from cli.contributing.update.apps.coverage import prove_coverage
from cli.contributing.update.apps.keys import (
    app_id,
    app_page,
    ask_client_id,
    ask_pem,
    confirm,
    new_app_url,
    new_credentials,
    read_private_key,
    set_secret,
    wait,
)
from cli.contributing.update.apps.spec import (
    APPS,
    KEYS_DELETED_VARIABLE,
    MAIN_BRANCH,
    MAIN_RULESET,
    MERGE_ENVIRONMENT,
    PERMISSION_LABELS,
    UPDATER_ENVIRONMENT,
    UPDATER_NAMES,
    AppSpec,
    NotYetError,
)


def ensure_environment(setup: Setup, env: str) -> None:
    """
    Args:
        setup: the run's state.
        env: the environment to create, restricted to ``main``.

    Raises:
        SystemExit: the environment exists with other deployment branches.
    """
    if environment_policies(setup, env) is not None:
        raise SystemExit(
            f"environment {env} {environment_problem(setup, env)}: open "
            f"https://github.com/{setup.repo}/settings/environments, press '{env}', "
            f"and under 'Deployment branches and tags' keep the single rule {MAIN_BRANCH}"
        )
    path = environment_path(setup, env)
    write(
        setup,
        "PUT",
        path,
        "-F",
        "deployment_branch_policy[protected_branches]=false",
        "-F",
        "deployment_branch_policy[custom_branch_policies]=true",
    )
    write(
        setup,
        "POST",
        f"{path}/deployment-branch-policies",
        "-f",
        f"name={MAIN_BRANCH}",
        "-f",
        "type=branch",
    )
    setup.say(f"   created environment {env}, restricted to {MAIN_BRANCH}")


def drop_stray_copies(setup: Setup) -> None:
    found = stray_copies(setup)
    if missing_secrets(setup, "merge") is not None:
        found = [(n, env) for n, env in found if not n.startswith("MERGE_APP_")]
        setup.say(
            f"   MERGE_APP_* copies stay until {MERGE_ENVIRONMENT} holds its own."
        )
    setup.say("   These copies are readable outside their main-only environment:")
    for name, env in found:
        setup.say(f"     {where(name, env)}")
    confirm(setup.ask, "   Delete them?")
    for name, env in found:
        scope = ["--env", env] if env else []
        setup.gh(["secret", "delete", name, "--repo", setup.repo, *scope], None)
        setup.say(
            f"   deleted {where(name, env)}; runs outside its main-only environment could read it"
        )


def rotate_updater_key(setup: Setup) -> None:
    slug = setup.slugs["updater"]
    say = setup.say
    say(f"   A fresh key for the updater App {slug}.")
    key, client_id = new_credentials(setup, slug)
    prove_coverage(setup, slug, key, client_id)
    set_secret(
        setup.gh, setup.repo, UPDATER_NAMES[0], client_id.encode(), UPDATER_ENVIRONMENT
    )
    set_secret(setup.gh, setup.repo, UPDATER_NAMES[1], key, UPDATER_ENVIRONMENT)
    say(f"   stored {', '.join(UPDATER_NAMES)} in environment {UPDATER_ENVIRONMENT}")
    setup.rotate = False
    confirm_old_keys_deleted(setup)


def confirm_old_keys_deleted(setup: Setup) -> None:
    say = setup.say
    say(f"   Open {app_page(setup.org, setup.slugs['updater'])}")
    say("   In the left menu open 'Credentials', tab 'Key pairs': delete every key")
    say("   except the newest one (the one created last, see its date).")
    question = "   Only the newest updater key is left? Type y once it is: "
    while setup.ask(question).strip().lower() != "y":
        say(
            "   Delete the older keys first; whoever holds one can mint tokens until then."
        )
    setup.gh(
        [
            "variable",
            "set",
            KEYS_DELETED_VARIABLE,
            "--repo",
            setup.repo,
            "--env",
            UPDATER_ENVIRONMENT,
            "--body",
            clock(time.time()),
        ],
        None,
    )
    say(f"   recorded the deletion as {KEYS_DELETED_VARIABLE} in {UPDATER_ENVIRONMENT}")


def create_app(setup: Setup, slug: str, spec: AppSpec) -> None:
    labels = " and ".join(PERMISSION_LABELS[p] for p in spec.permissions)
    setup.say(f"   Open {new_app_url(setup.org, setup.repo, slug, spec.permissions)}")
    setup.say(
        f"   The form is prefilled: name {slug}, private, no webhook, {labels} read and write."
    )
    wait(setup.ask, "Scroll down and press 'Create GitHub App'.")
    if app_id(setup, slug) is None:
        raise SystemExit(f"GitHub knows no App {slug} yet; create it with that link")


def onboard_app(setup: Setup, role: str) -> None:
    spec = APPS[role]
    slug = setup.slugs[role]
    if app_id(setup, slug) is None:
        create_app(setup, slug, spec)
    key, client_id = new_credentials(setup, slug)
    setup.say(
        "   In the left menu open 'Install App', press 'Install' next to the organization,"
    )
    setup.say(
        f"   choose 'Only select repositories', pick {setup.name}, press 'Install'."
    )
    confirm(setup.ask, f"   {slug} is installed on {setup.repo} alone?")
    prove_coverage(setup, slug, key, client_id)
    set_secret(
        setup.gh, setup.repo, spec.names[0], client_id.encode(), spec.environment
    )
    set_secret(setup.gh, setup.repo, spec.names[1], key, spec.environment)
    home = (
        f"environment {spec.environment}" if spec.environment else "repository secrets"
    )
    setup.say(f"   stored {', '.join(spec.names)} in {home}")
    if role == "translate":
        setup.say(f"   never add {slug} to a bypass list")


def install_hint(
    setup: Setup, slug: str, spec: AppSpec, inst: dict | None
) -> list[str]:
    if inst is None:
        return [
            f"Open {app_page(setup.org, slug)}/installations",
            f"press 'Install' next to {setup.org}, choose 'Only select repositories',",
            f"pick {setup.name}, press 'Install'.",
        ]
    settings = f"https://github.com/organizations/{setup.org}/settings/installations/{inst['id']}"
    if inst.get("repository_selection") != "selected":
        return [
            f"Open {settings}",
            f"under 'Repository access' choose 'Only select repositories', pick {setup.name}, press 'Save'.",
        ]
    labels = ", ".join(PERMISSION_LABELS[p] for p in spec.permissions)
    return [
        f"Open {app_page(setup.org, slug)}/permissions",
        f"under 'Repository permissions' set {labels} to 'Read and write', press 'Save changes';",
        f"then open {settings} and press 'Review request', then 'Accept new permissions'.",
    ]


def fix_installations(setup: Setup) -> None:
    found = installations(setup)
    for role, spec in APPS.items():
        slug = setup.slugs[role]
        problem = installation_problem(slug, spec, found.get(slug))
        if problem is not None:
            setup.say(f"   {problem}:")
            for line in install_hint(setup, slug, spec, found.get(slug)):
                setup.say(f"     {line}")
    wait(setup.ask, "Fix every installation listed above.")


def explain_coverage(setup: Setup) -> None:
    setup.say(
        "   Only a loaded App key proves that its installation covers the repository:"
    )
    setup.say(
        "   the key step of an App (onboarding, or --rotate-updater for the updater"
    )
    setup.say("   App) mints a probe token for this repository and revokes it at once.")
    setup.say(
        "   Without a key step, '--prove translate' (or merge, updater) asks for a .pem"
    )
    setup.say(
        "   of that App you still hold, or a fresh one you delete afterwards under"
    )
    setup.say("   'Credentials', and writes no secret.")


def prove_held_key(setup: Setup, role: str) -> None:
    slug = setup.slugs[role]
    setup.say(
        f"\nProve the installation of {slug} with a key you hold; no secret is written."
    )
    pem = ask_pem(setup.ask, setup.say, setup.downloads, 0.0)
    key = read_private_key(pem)
    setup.pems.append(pem)
    prove_coverage(setup, slug, key, ask_client_id(setup.ask, setup.say, slug))


def guide_update_ruleset(setup: Setup) -> None:
    ruleset = update_ruleset(setup)
    base = f"https://github.com/{setup.repo}/settings/rules"
    url = f"{base}/{ruleset['id']}" if ruleset else f"{base}/new?target=branch"
    say = setup.say
    say(f"   Open {url}")
    if ruleset is None:
        say("   (A ruleset for these branches with an 'Exclude' pattern: edit that one")
        say(f"   under {base} instead and delete its exclude patterns.)")
    say("   1. 'Ruleset Name': Update branches; 'Enforcement status': Active.")
    say(
        "   2. 'Bypass list': press 'Add bypass', tick 'Repository admin', 'Dependabot'"
    )
    say(
        f"      and '{setup.slugs['updater']}', press 'Add selected'; each with 'Always allow'."
    )
    say("      Delete every other entry through its '...' menu.")
    say("   3. 'Target branches': press 'Add target', 'Include by pattern', type")
    say("      update/** and press 'Add Inclusion pattern'; repeat with dependabot/**.")
    say("   4. 'Branch rules': tick 'Restrict creations', 'Restrict updates' and")
    say("      'Restrict deletions'; untick every other rule.")
    say("   5. Press 'Create' (or 'Save changes' on an existing ruleset).")
    wait(setup.ask, "The ruleset is saved.")


def settle_updater_key(setup: Setup) -> None:
    """
    Args:
        setup: the run's state.

    Raises:
        NotYetError: the hour after the old keys' deletion is not over; its
            message is the local time it ends.
    """
    age = key_age(setup)
    if age.stored is None or predates_translation(age):
        rotate_updater_key(setup)
    elif age.deleted is None or age.deleted < age.stored:
        confirm_old_keys_deleted(setup)
    ready = key_ready_at(setup)
    if ready is not None and ready > time.time():
        raise NotYetError(clock(ready))


def retire_branch(setup: Setup, branch: str, sha: str) -> None:
    head = get(setup, f"repos/{setup.repo}/git/ref/heads/{branch}") or {}
    if head.get("object", {}).get("sha") != sha:
        setup.say(f"   kept branch {branch}: its head changed since the listing")
        return
    query = f"state=open&head={quote(f'{setup.org}:{branch}')}&per_page=100"
    for pull in items(setup, f"repos/{setup.repo}/pulls?{query}", ".[]") or []:
        write(
            setup,
            "PATCH",
            f"repos/{setup.repo}/pulls/{pull['number']}",
            "-f",
            "state=closed",
        )
        setup.say(f"   closed pull request #{pull['number']}")
    write(setup, "DELETE", f"repos/{setup.repo}/git/refs/heads/{branch}")
    setup.say(f"   deleted branch {branch}")


def delete_stale_branches(setup: Setup) -> None:
    cutoff = stale_cutoff(setup)
    if cutoff is None:
        return
    stale = stale_branches(setup, cutoff)
    setup.say(
        f"   Heads pushed before {clock(cutoff)} may carry a token of an old key"
        " or predate the current update-branch ruleset:"
    )
    for branch, _sha in stale:
        setup.say(f"     {branch}")
    setup.say("   The next updater run and Dependabot open fresh ones.")
    confirm(setup.ask, "   Delete these branches and close their open pull requests?")
    for branch, sha in stale:
        retire_branch(setup, branch, sha)


def guide_main_bypass(setup: Setup) -> None:
    state = main_bypass(setup)
    if state.ruleset is None:
        raise SystemExit(f"no ruleset named {MAIN_RULESET} in {setup.repo}")
    merge = setup.slugs["merge"]
    say = setup.say
    say(f"   Open https://github.com/{setup.repo}/settings/rules/{state.ruleset['id']}")
    say("   Scroll to 'Bypass list'.")
    for slug in state.banned:
        say(f"   ⚠️ Next to {slug} open the '...' menu and press 'Delete bypass'.")
    if not state.merge_ready:
        say(
            f"   List every workflow on {MAIN_BRANCH} that declares the environment "
            f"{UPDATER_ENVIRONMENT} or {MERGE_ENVIRONMENT}, pull_request_target and"
        )
        say("   workflow_run jobs included (checked by hand):")
        for env in (UPDATER_ENVIRONMENT, MERGE_ENVIRONMENT):
            say(
                f"   https://github.com/search?q=repo%3A{setup.repo}+"
                f"path%3A.github%2Fworkflows+{env}&type=code"
            )
        confirm(
            setup.ask,
            "   None of their jobs checks out or runs pull-request code?",
        )
        for number, check in ((1, update_ruleset_problem), (4, stale_problem)):
            lost = check(setup)
            if lost is not None:
                raise SystemExit(
                    f"prerequisite {number} no longer holds ({lost}); the merge App "
                    f"stays off the {MAIN_RULESET} bypass list"
                )
        say(f"   Press 'Add bypass', tick '{merge}', press 'Add selected'.")
        say(f"   Next to {merge} switch 'Always allow' to 'For pull requests only'.")
    say("   Press 'Save changes' at the bottom.")
    wait(setup.ask, f"The {MAIN_RULESET} ruleset is saved.")
