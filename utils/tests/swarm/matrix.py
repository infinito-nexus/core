"""Swarm variant-matrix round orchestrator."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from cli.meta.ci.carry.upgrade import upgrade_applications
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils import PROJECT_ROOT
from utils.github.variant.parts import ALL_PARTS, LAB, WHOLE, ends_after_first
from utils.security.deploy import deploy_inventory_overrides
from utils.storage.constrained import host_storage_constrained
from utils.tests.swarm import lab, sbom_seed
from utils.tests.swarm.deploy import (
    deploy_backup_host,
    deploy_proxmox_host,
    deploy_round,
    first_tested_by,
    tested_by,
)
from utils.tests.swarm.derive_includes import derive_includes, variant_scope
from utils.tests.swarm.extend_inventory import SWARM_NODES, mesh_enabled
from utils.tests.swarm.extra_vars import with_extra_vars
from utils.tests.swarm.lab_ports import lab_port_overrides
from utils.tests.swarm.mesh import (
    bootstrap_mesh,
    converge_mesh,
    lab_sudo_without_prompt,
    layout_applications,
    mesh_controller,
    switch_to_mesh_transport,
    write_mesh,
)
from utils.tests.swarm.room import make_room
from utils.tests.swarm.run import run_step
from utils.tests.swarm.watchdog import DISK_FLOOR_MB
from utils.tests.swarm.write.extras import ensure_swarm_keypairs

_SWARM_DIR = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "swarm"
_SWARM_SCRIPTS = _SWARM_DIR / "routine"
_ROLES_DIR = str(PROJECT_ROOT / "roles")
_DEFAULT_INVENTORY_DIR = "/tmp/inv"  # noqa: S108 - ephemeral swarm-test inventory base in CI
EXTRAS_FILE = "swarm-nfs-extras.yml"
DEPLOY_EXTRAS_FILE = "swarm-nfs-extras.deploy.yml"


def _provision(
    *, app_id: str, inv_dir: str, round_variants: dict[str, int], vars_payload: dict
) -> int:
    env = os.environ.copy()
    env["APP_ID"] = app_id
    env["INFINITO_INVENTORY_DIR"] = inv_dir
    env["INFINITO_APP_VARIANTS"] = json.dumps(round_variants, sort_keys=True)
    env["INFINITO_VARS_PAYLOAD"] = json.dumps(vars_payload)
    return run_step(
        ["bash", str(_SWARM_SCRIPTS / "02_provision_inventory.sh")],
        env=env,
        label=f"provision inventory ({inv_dir})",
    )


def _extend_inventory(
    *, app_id: str, inv_dir: str, round_variants: dict[str, int]
) -> int:
    env = os.environ.copy()
    env["APP_ID"] = app_id
    env["INV_PATH"] = f"{inv_dir}/devices.yml"
    env["INFINITO_APP_VARIANTS"] = json.dumps(round_variants, sort_keys=True)
    return run_step(
        ["python3", "-m", "utils.tests.swarm.extend_inventory"],
        env=env,
        label="extend inventory (workers + group memberships)",
    )


def _force_shared_db(*, inv_dir: str) -> int:
    env = os.environ.copy()
    env["INV_DIR"] = inv_dir
    return run_step(
        ["python3", "-m", "utils.tests.swarm.force_shared_db"],
        env=env,
        label="force shared DB (swarm: embedded DB is compose-only)",
    )


def _write_extras(*, extras_path: str) -> int:
    env = os.environ.copy()
    env["OUT_PATH"] = extras_path
    return run_step(
        ["python3", "-m", "utils.tests.swarm.write.extras"],
        env=env,
        label=f"write runtime extras ({extras_path})",
    )


def _reset_credentials(
    *, app_id: str, inv_dir: str, round_variants: dict[str, int]
) -> int:
    """Regenerate the round's credentials so the update pass has to carry them."""
    return run_step(
        [
            "python3",
            "-m",
            "cli.administration.inventory.credentials.reset",
            "--inventory-dir",
            inv_dir,
            "--host",
            os.environ["MGR"],
            "--schema",
            "--users",
            "--include",
            *derive_includes(app_id, variants=round_variants),
            "--app-variants",
            json.dumps(round_variants, sort_keys=True),
            "--mirror",
            "--mirror-keep",
            "applications.svc-net-wireguard",
            "--backup",
            "--except",
            "administrator",
        ],
        env=os.environ.copy(),
        label="reset credentials (rotation gate before the update pass)",
    )


def _converge_and_verify(*, app_id: str) -> int:
    env = os.environ.copy()
    env["APP_ID"] = app_id
    rc = run_step(
        ["bash", str(_SWARM_SCRIPTS / "03_wait_converge.sh")],
        env=env,
        label="wait for stack convergence",
    )
    if rc != 0:
        return rc
    return run_step(
        ["bash", str(_SWARM_SCRIPTS / "04_verify_reachable.sh")],
        env=env,
        label="verify reachability",
    )


def _drill_env(*, app_id: str, inv_dir: str, extras_path: str) -> dict[str, str]:
    env = os.environ.copy()
    env["APP_ID"] = app_id
    env["INFINITO_INVENTORY_DIR"] = inv_dir
    env["DRILL_EXTRAS"] = extras_path
    env["DISK_FLOOR_MB"] = str(DISK_FLOOR_MB)
    return env


def _drill_is_coming(*, app_id: str, inv_dir: str, extras_path: str) -> bool:
    env = _drill_env(app_id=app_id, inv_dir=inv_dir, extras_path=extras_path)
    env["DRILL_PROBE"] = "true"
    probe = subprocess.run(
        ["bash", str(_SWARM_SCRIPTS / "backup" / "base.sh")],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    if "DRILL=no" in probe.stdout:
        return False
    if "DRILL=yes" not in probe.stdout:
        print(f"=== drill probe gave no verdict for {app_id}; assuming it drills ===")
    return True


def _backup_phase(
    *, app_id: str, inv_dir: str, deploy_extras: str, drill_extras: str
) -> int:
    rc = make_room()
    if rc == 0:
        rc = deploy_backup_host(
            app_id=app_id, inv_dir=inv_dir, extras_path=deploy_extras
        )
    if rc == 0:
        rc = run_step(
            ["bash", str(_SWARM_SCRIPTS / "backup" / "base.sh")],
            env=_drill_env(app_id=app_id, inv_dir=inv_dir, extras_path=drill_extras),
            label="backup + restore DR drill",
        )
    return rc


def _verify_recovered_marker(*, app_id: str) -> int:
    return run_step(
        ["bash", str(_SWARM_SCRIPTS / "backup" / "verify_recovered_marker.sh")],
        env={**os.environ, "APP_ID": app_id},
        label="verify recovered marker (post update pass)",
    )


def _mesh_prologue(
    *, app_id: str, inv_dir: str, round_variants: dict[str, int], rotate: bool
) -> int:
    """Put every node and the controller on the mesh, then move the transport.

    Args:
        app_id: primary application of the round.
        inv_dir: inventory directory of the round.
        round_variants: the round's ``{app_id: variant_index}`` map.
        rotate: mint fresh mesh keys before the converge. False for the
            upgrade pass of a migration row: its carried inventory already
            reaches the nodes over the mesh, and a node converged onto new
            keys drops the controller, which still holds the old ones.
    """
    rc = bootstrap_mesh(inv_dir=inv_dir)
    if rc == 0:
        rc = lab_sudo_without_prompt(inv_dir=inv_dir)
    if rc == 0:
        rc = _reset_credentials(
            app_id=app_id, inv_dir=inv_dir, round_variants=round_variants
        )
    if rc == 0:
        rc = write_mesh(inv_dir=inv_dir, rotate=rotate)
    if rc == 0:
        rc = converge_mesh(inv_dir=inv_dir)
    if rc == 0:
        rc = mesh_controller(inv_dir=inv_dir)
    if rc == 0:
        rc = switch_to_mesh_transport(inv_dir=inv_dir)
    return rc


def _carry(*, inv_dir: str) -> int:
    return run_step(
        ["python3", "-m", "cli.meta.ci.carry", inv_dir],
        env=os.environ.copy(),
        label=f"carry the baseline inventory's credentials ({inv_dir})",
    )


def _purge(*, purge_set: tuple[str, ...]) -> int:
    if not purge_set:
        return 0
    return run_step(
        ["bash", str(_SWARM_DIR / "utils" / "clean" / "purge_stacks.sh")],
        env={**os.environ, "apps": ",".join(purge_set)},
        label=f"purge prior-round stacks ({', '.join(purge_set)})",
    )


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    from cli.administration.deploy.development.variant_select import add_variant_args

    p = argparse.ArgumentParser(
        prog="utils.tests.swarm.matrix",
        description=(
            "Iterate the variant-matrix rounds of one application against the "
            "live swarm test cluster."
        ),
    )
    p.add_argument(
        "--id",
        "--app",
        dest="app",
        default=os.environ.get("APP_ID"),
        help="Primary application id (default: $APP_ID).",
    )
    p.add_argument(
        "--inventory-dir",
        # nocheck: environ-get-default  the fallback is this module's own _DEFAULT_INVENTORY_DIR constant, and matrix.py is itself the process that exports INFINITO_INVENTORY_DIR to the rounds below it
        default=os.environ.get(
            "INFINITO_INVENTORY_DIR", _DEFAULT_INVENTORY_DIR
        ),  # nocheck: swarm-test base; matrix sets it per round, compose resolves the key via its own handler
        help=(
            "Base inventory dir; the planner derives per-round folders "
            "<dir>-<n> (default: $INFINITO_INVENTORY_DIR or /tmp/inv)."
        ),
    )
    p.add_argument(
        "--migration-upgrade",
        action="store_true",
        help=(
            "Run as the upgrade pass of a migration row: carry the baseline's "
            "inventory first and confirm the backups an upgrade asks for."
        ),
    )
    p.add_argument(
        "--part",
        default="",
        choices=(*WHOLE, *ALL_PARTS, LAB),
        help=(
            "Run one job of a split round: 'first' ends after the initial "
            "deploy and its tests, 'second' leaves those tests to the first "
            "job, but for suites that span both deploys, and goes on to the "
            "update pass, 'third' does the same and shares the tests of "
            "that pass with 'second'; every later one runs the browser "
            "suites the role moved to it; 'lab' is the initial deploy alone, "
            "untested, for another suite. Default: the whole round."
        ),
    )
    add_variant_args(p, action="deploy")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    app_id = (args.app or "").strip()
    if not app_id:
        raise SystemExit("swarm-matrix: no application id (set $APP_ID or pass --id)")

    from cli.administration.deploy.development.inventory import (
        _bake_overrides,
        _resolve_variant_payloads,
        plan_dev_inventory_matrix,
    )
    from cli.administration.deploy.development.variant_select import (
        apply_variant_filter,
    )

    plan = plan_dev_inventory_matrix(
        roles_dir=_ROLES_DIR,
        primary_apps=[app_id],
        base_inventory_dir=str(args.inventory_dir),
    )
    try:
        plan = apply_variant_filter(plan, args)
    except ValueError as exc:
        raise SystemExit(f"--variant: {exc}") from exc

    total = len(plan)
    if args.migration_upgrade:
        rc = _carry(inv_dir=str(args.inventory_dir))
        if rc != 0:
            return rc
    rc = 0
    meshed = mesh_enabled()
    scan_pin = deploy_inventory_overrides()
    for plan_index, (
        round_index,
        inv_dir,
        round_variants,
        round_include,
        round_purge_set,
    ) in enumerate(plan):
        inv_root = inv_dir.rstrip("/")

        if plan_index > 0:
            rc = _purge(purge_set=round_purge_set)
            if rc != 0:
                return rc

        variant_payloads = _resolve_variant_payloads(
            roles_dir=_ROLES_DIR,
            include=variant_scope(app_id, variants=round_variants),
            active_variants=round_variants,
        )
        variant_payloads = lab.without_engine_exposure(variant_payloads)
        from utils.tests.swarm.backup_repos import backup_provider_ips
        from utils.tests.swarm.write.extras import backup_applications_overrides

        providers = backup_provider_ips(
            app_id=app_id,
            variants=round_variants,
            manager=os.environ["MGR_IP"],
            nfs_server=os.environ["NFS_IP"],
        )
        print(
            f"=== swarm-matrix: remote-2-local backup providers "
            f"(round {round_index}): {', '.join(providers)} ===",
            flush=True,
        )
        pubkeys = ensure_swarm_keypairs()
        applications = lab.application_overrides(
            backup_applications_overrides(providers)
        )
        if meshed:
            applications = merge_with_defaults(applications, layout_applications())
        applications = merge_with_defaults(applications, scan_pin)
        applications = merge_with_defaults(
            applications, lab_port_overrides(round_include)
        )
        if args.migration_upgrade:
            applications = merge_with_defaults(applications, upgrade_applications())
        base_overrides = {
            "applications": applications,
            "users": {
                name: {"authorized_keys": [key]} for name, key in pubkeys.items()
            },
            "STORAGE_CONSTRAINED": host_storage_constrained(
                [app_id],
                round_variants,
                local_vantage="/",
                store_nodes=len(SWARM_NODES),
            ),
        }
        vars_payload = _bake_overrides(
            base_overrides=with_extra_vars(base_overrides),
            variant_payloads=variant_payloads,
        )
        extras_path = f"{inv_root}/{EXTRAS_FILE}"
        deploy_extras = f"{inv_root}/{DEPLOY_EXTRAS_FILE}"

        rc = _provision(
            app_id=app_id,
            inv_dir=inv_root,
            round_variants=round_variants,
            vars_payload=vars_payload,
        )
        if rc == 0:
            rc = _force_shared_db(inv_dir=inv_root)
        if rc == 0:
            rc = _extend_inventory(
                app_id=app_id, inv_dir=inv_root, round_variants=round_variants
            )
        if rc == 0:
            rc = write_mesh(inv_dir=inv_root)
        if rc == 0:
            rc = _write_extras(extras_path=extras_path)

        deploy_args = {
            "app_id": app_id,
            "inv_dir": inv_root,
            "extras_path": deploy_extras,
            "round_index": round_index,
            "total": total,
            "migration_upgrade": args.migration_upgrade,
        }
        drills = (
            rc == 0
            and round_index == 0
            and args.part != LAB
            and _drill_is_coming(
                app_id=app_id, inv_dir=inv_root, extras_path=extras_path
            )
        )
        if rc == 0 and meshed:
            rc = _mesh_prologue(
                app_id=app_id,
                inv_dir=inv_root,
                round_variants=round_variants,
                rotate=not args.migration_upgrade,
            )
        proxmox_args = {
            "app_id": app_id,
            "inv_dir": inv_root,
            "extras_path": deploy_extras,
            "round_index": round_index,
        }
        if rc == 0:
            rc = deploy_round(
                **deploy_args,
                tests=first_tested_by(app_id, round_index, args.part, round_include),
            )
        if rc == 0:
            rc = deploy_proxmox_host(**proxmox_args)
        if rc == 0:
            rc = _converge_and_verify(app_id=app_id)
        if rc == 0 and drills:
            rc = _backup_phase(
                app_id=app_id,
                inv_dir=inv_root,
                deploy_extras=deploy_extras,
                drill_extras=extras_path,
            )
        if rc == 0 and ends_after_first(app_id, str(round_index), args.part):
            continue
        if rc == 0 and not meshed:
            rc = _reset_credentials(
                app_id=app_id, inv_dir=inv_root, round_variants=round_variants
            )
        if rc == 0:
            rc = deploy_round(
                **deploy_args,
                update_pass=True,
                tests=tested_by(app_id, round_index, args.part, round_include),
            )
        if rc == 0:
            rc = deploy_proxmox_host(**proxmox_args, update_pass=True)
        if rc == 0:
            rc = _converge_and_verify(app_id=app_id)
        if rc == 0 and round_index == 0:
            rc = _verify_recovered_marker(app_id=app_id)
        if rc != 0:
            return rc

    return rc


if __name__ == "__main__":
    raise SystemExit(sbom_seed.seeding(main)(sys.argv[1:]))
