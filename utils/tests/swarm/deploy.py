from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.github.variant.parts import (
    BROWSER_PARTS,
    FIRST,
    SECOND,
    THIRD,
    WHOLE,
    ends_after_first,
    job_suites,
    moved_suites,
    parts_of,
    prune_floor,
    sign_in_roles,
    spanning_roles,
)
from utils.tests.swarm.extend_inventory import (
    PROXMOX_HOST,
    drop_backup_manager_vars,
    drop_network_mode,
)
from utils.tests.swarm.extra_vars import ip_flavor_switch_args
from utils.tests.swarm.proxmox_host import INVENTORY as PROXMOX_INVENTORY
from utils.tests.swarm.run import run_step

if TYPE_CHECKING:
    from collections.abc import Iterable

_SWARM_EXTRAS_VARS = "inventories/development/swarm.yml"
_SKIPPED_MODES = ("--skip-cleanup", "--skip-backup")
_ONLY_BROWSER = (
    "DEPLOY_RUNS_CLI_TESTS=false",
    "DEPLOY_RUNS_DETACHED_SERVICES=false",
)


def reset_target() -> int:
    nodes = [
        arg for name in ("MGR", "WRK1", "WRK2") for arg in ("--node", os.environ[name])
    ]
    return run_step(
        [
            "python3",
            "-m",
            "cli.administration.deploy.development",
            "target-reset",
            "--lab",
            os.environ["SWARM_LAB_NETWORK"],
            *nodes,
        ],
        env=os.environ.copy(),
        label="reset the shared target onto the lab",
    )


def untested(apps: Iterable[str]) -> tuple[str, ...]:
    """
    Args:
        apps: the roles the round deploys.

    Returns:
        The extra vars of a first deploy whose tests another job runs: no CLI
        test, no detached service and no browser test, except the suites that read after the second
        deploy what they planted after the first
        (:func:`utils.github.variant.parts.spanning_roles`), without the
        workspace suites, which run in one deploy only.
    """
    spanning = spanning_roles(apps)
    browser = (
        (
            f"test_e2e_playwright_only_roles={','.join(spanning)}",
            "DEPLOY_RUNS_WORKSPACE_SPECS=false",
        )
        if spanning
        else ("DEPLOY_RUNS_BROWSER_TESTS=false",)
    )
    return (*_ONLY_BROWSER, *browser)


def _without_moved(app: str, variant: str, after: str) -> tuple[str, ...]:
    moved = moved_suites(app, variant, after)
    return (f"test_e2e_playwright_skip_roles={','.join(moved)}",) if moved else ()


def _moved_to(
    app: str, variant: str, part: str, apps: Iterable[str]
) -> tuple[str, ...]:
    suites = [*sign_in_roles(apps), *job_suites(app, variant, part)]
    return (*_ONLY_BROWSER, f"test_e2e_playwright_only_roles={','.join(suites)}")


def first_tested_by(
    app: str, variant: int, part: str, apps: Iterable[str]
) -> tuple[str, ...]:
    """
    Args:
        app: the role of the row.
        variant: its variant index.
        part: the job of the row, empty for a whole row.
        apps: the roles the round deploys.

    Returns:
        The extra vars of the first deploy of *part*: ``first`` skips the
        browser suites that jobs of their own run after this deploy, such a job
        runs nothing else, and a job that goes on to the second deploy runs no
        test here (:func:`untested`).
    """
    row = str(variant)
    if part in WHOLE:
        return ()
    if part == FIRST:
        return _without_moved(app, row, FIRST)
    if ends_after_first(app, row, part):
        return _moved_to(app, row, part, apps)
    floor = prune_floor(app, row)
    return (
        *untested(apps if part == SECOND else ()),
        *((f"COMPOSE_PRUNE_FREE_FLOOR_MIB={floor}",) if floor else ()),
    )


def tested_by(
    app: str, variant: int, part: str, apps: Iterable[str] = ()
) -> tuple[str, ...]:
    """
    Args:
        app: the role of the row.
        variant: its variant index.
        part: the job of the row, empty for a whole row.
        apps: the roles the round deploys.

    Returns:
        The extra vars of the second deploy of *part*. In a row with a third
        job ``second`` runs the browser tests, ``third`` the CLI tests and the
        detached services. ``second`` skips the browser suites that jobs of
        their own run after this deploy, and such a job runs nothing else.
    """
    row = str(variant)
    if part in BROWSER_PARTS:
        return _moved_to(app, row, part, apps)
    if part == THIRD:
        return ("DEPLOY_RUNS_BROWSER_TESTS=false",)
    if part != SECOND:
        return ()
    has_third = THIRD in parts_of(app, row, "swarm")
    return (
        *(_ONLY_BROWSER if has_third else ()),
        *_without_moved(app, row, SECOND),
    )


def deploy_round(
    *,
    app_id: str,
    inv_dir: str,
    extras_path: str,
    round_index: int,
    total: int,
    update_pass: bool = False,
    upgrade: bool = False,
    migration_upgrade: bool = False,
    tests: tuple[str, ...] = (),
) -> int:
    """Reset the shared target, then run one deploy of the round.

    Args:
        update_pass: run it as the update pass, with the flavor switch of
            :func:`utils.tests.swarm.extra_vars.ip_flavor_switch_args`.
        upgrade: run the initial pass over the release's deploy with
            ``--migrate`` and print Ansible's diff, which the parity check
            reads.
        migration_upgrade: the stack is one an older release deployed, so drop
            the vhosts of the domains it no longer serves, as an update of a
            server does, and run the initial pass with ``--migrate``.
        tests: extra vars that narrow the tests after the deploy
            (:func:`first_tested_by`, :func:`tested_by`); empty runs all.
    """
    from cli.administration.deploy.development.deploy.run import pin_deploy_image

    rc = reset_target()
    if rc != 0:
        return rc
    env = os.environ.copy()
    env["APP_ID"] = app_id
    pin_deploy_image(env)
    cmd = [
        "python3",
        "-m",
        "cli.administration.deploy.swarm",
        f"{inv_dir}/devices.yml",
        "-p",
        f"{inv_dir}/.password",
        "--skip-build",
        "--skip-pull",
        *_SKIPPED_MODES,
        "-e",
        f"@{_SWARM_EXTRAS_VARS}",
        "-e",
        f"@{extras_path}",
        "-e",
        f"VARIANT_INDEX={json.dumps(round_index)}",
        "-e",
        f"PRIMARY_APPS={json.dumps([app_id], separators=(',', ':'))}",
    ]
    if migration_upgrade:
        cmd += ["-e", "CLN_DOMAINS_ENABLED=true"]
    for extra in tests:
        cmd += ["-e", extra]
    pass_label = (
        f"matrix-deploy: round {round_index + 1}/{total} "
        f"variants=[{round_index}] apps=['{app_id}']"
    )
    if update_pass:
        switch = ip_flavor_switch_args()
        cmd += ["-e", "DEPLOY_IS_UPDATE=true", *switch]
        label = " ".join([f"update pass (round {round_index + 1}/{total})", *switch])
        print(f"=== {pass_label} PASS 2 (update) ===", flush=True)
    else:
        upgrade_args = ["--migrate"] if upgrade or migration_upgrade else []
        upgrade_args += ["--diff"] if upgrade else []
        cmd += upgrade_args
        label = " ".join([f"deploy round {round_index + 1}/{total}", *upgrade_args])
        print(f"=== {pass_label} PASS 1 (initial) ===", flush=True)
    return run_step(env=env, cmd=cmd, label=label)


def deploy_backup_host(*, app_id: str, inv_dir: str, extras_path: str) -> int:
    drop_backup_manager_vars(inv_dir)
    env = os.environ.copy()
    env["APP_ID"] = app_id
    cmd = [
        "python3",
        "-m",
        "cli.administration.deploy.dedicated",
        f"{inv_dir}/backup.yml",
        "-p",
        f"{inv_dir}/.password",
        "--skip-build",
        "--skip-pull",
        *_SKIPPED_MODES,
        "-e",
        f"@{_SWARM_EXTRAS_VARS}",
        "-e",
        f"@{extras_path}",
    ]
    return run_step(env=env, cmd=cmd, label="deploy backup host (backup.yml)")


def deploy_proxmox_host(
    *,
    app_id: str,
    inv_dir: str,
    extras_path: str,
    round_index: int,
    update_pass: bool = False,
) -> int:
    """
    Args:
        app_id: the round's primary application.
        inv_dir: inventory directory of the round.
        extras_path: the round's deploy extras file.
        round_index: variant index of the round.
        update_pass: run it as the update pass.

    Returns:
        The exit status; 0 without a deploy when the round wrote no
        Proxmox host inventory.
    """
    inventory = Path(inv_dir) / PROXMOX_INVENTORY
    if not inventory.is_file():
        return 0
    drop_network_mode(inv_dir, PROXMOX_HOST)
    env = os.environ.copy()
    env["APP_ID"] = app_id
    cmd = [
        "python3",
        "-m",
        "cli.administration.deploy.dedicated",
        str(inventory),
        "--limit",
        PROXMOX_HOST,
        "-p",
        f"{inv_dir}/.password",
        "--skip-build",
        "--skip-pull",
        *_SKIPPED_MODES,
        "-e",
        f"@{_SWARM_EXTRAS_VARS}",
        "-e",
        f"@{extras_path}",
        "-e",
        f"VARIANT_INDEX={json.dumps(round_index)}",
        "-e",
        f"PRIMARY_APPS={json.dumps([app_id], separators=(',', ':'))}",
    ]
    if update_pass:
        cmd += ["-e", "DEPLOY_IS_UPDATE=true"]
    return run_step(env=env, cmd=cmd, label=f"deploy Proxmox host ({inventory.name})")


def sync_role(*, app_id: str, inv_dir: str, extras_path: str, round_index: int) -> int:
    """Run the role of one application again against the live cluster.

    Unlike deploy_round it leaves the shared target as it is: the sync works on
    the running stack.

    Args:
        app_id: application whose role runs again.
        inv_dir: inventory directory of the round the cluster runs.
        extras_path: the round's deploy extras file.
        round_index: variant index of that round.
    """
    from cli.administration.deploy.dedicated.command import parse_args
    from cli.administration.deploy.dedicated.modes import build_modes_from_args
    from cli.administration.deploy.dedicated.runner import deploy_ansible_playbook
    from cli.administration.deploy.development.deploy.run import pin_deploy_image

    devices = f"{inv_dir}/devices.yml"
    args, _, modes_spec = parse_args([devices, *_SKIPPED_MODES])
    env = os.environ.copy()
    env["APP_ID"] = app_id
    pin_deploy_image(env)
    cmd = [
        deploy_ansible_playbook(str(PROJECT_ROOT)),
        "-i",
        devices,
        "playbook-sync.yml",
        "-l",
        app_id,
        "--vault-password-file",
        f"{inv_dir}/.password",
        "-e",
        json.dumps(build_modes_from_args(modes_spec, args)),
        "-e",
        f"@{_SWARM_EXTRAS_VARS}",
        "-e",
        f"@{extras_path}",
        "-e",
        f"VARIANT_INDEX={json.dumps(round_index)}",
        "-e",
        f"PRIMARY_APPS={json.dumps([app_id], separators=(',', ':'))}",
        "-e",
        json.dumps({"APPLICATIONS_WHITELIST": [app_id], "sync_scope": "role"}),
    ]
    return run_step(env=env, cmd=cmd, label=f"role sync {app_id} (round {round_index})")
