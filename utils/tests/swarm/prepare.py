"""Inventory and runtime extras of one swarm-matrix round."""

from __future__ import annotations

import json
import os
from pathlib import Path

from cli.meta.ci.carry.upgrade import upgrade_applications
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils import PROJECT_ROOT
from utils.cache import ROLES_DIR
from utils.storage.constrained import host_storage_constrained
from utils.tests.swarm.derive_includes import variant_scope
from utils.tests.swarm.extend_inventory import SWARM_NODES
from utils.tests.swarm.extra_vars import with_extra_vars, with_ip_flavor
from utils.tests.swarm.lab_ports import lab_port_overrides
from utils.tests.swarm.mesh import layout_applications, write_mesh
from utils.tests.swarm.run import run_step
from utils.tests.swarm.write.extras import ensure_swarm_keypairs

_PROVISION_SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "02_provision_inventory.sh"
)


def _provision(
    *, app_id: str, inv_dir: str, round_variants: dict[str, int], vars_payload: dict
) -> int:
    env = os.environ.copy()
    env["APP_ID"] = app_id
    env["INFINITO_INVENTORY_DIR"] = inv_dir
    env["INFINITO_APP_VARIANTS"] = json.dumps(round_variants, sort_keys=True)
    env["INFINITO_VARS_PAYLOAD"] = json.dumps(vars_payload)
    return run_step(
        ["bash", str(_PROVISION_SCRIPT)],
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


def prepare_round(
    *,
    app_id: str,
    inv_dir: str,
    round_index: int,
    round_variants: dict[str, int],
    round_include: list[str],
    extras_path: str,
    meshed: bool,
    scan_pin: dict,
    migration_upgrade: bool,
) -> int:
    """Provision the round's inventory and write its runtime extras.

    Args:
        app_id: primary application of the round.
        inv_dir: inventory directory of the round.
        round_index: variant index of the round.
        round_variants: the round's ``{app_id: variant_index}`` map.
        round_include: the applications the round deploys.
        extras_path: where the runtime extras land.
        meshed: the round deploys the WireGuard mesh.
        scan_pin: inventory overrides of the deploy's vulnerability scan.
        migration_upgrade: the round upgrades the stack of an older release,
            so confirm the backups that upgrade asks for.

    Returns:
        The exit code of the first step that failed, else 0.
    """
    from cli.administration.deploy.development.inventory import (
        _bake_overrides,
        _resolve_variant_payloads,
    )
    from utils.tests.swarm.backup_repos import backup_provider_ips
    from utils.tests.swarm.write.extras import backup_applications_overrides

    variant_payloads = _resolve_variant_payloads(
        roles_dir=str(ROLES_DIR),
        include=variant_scope(app_id, variants=round_variants),
        active_variants=round_variants,
    )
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
    applications = backup_applications_overrides(providers)
    if meshed:
        applications = merge_with_defaults(applications, layout_applications())
    applications = merge_with_defaults(applications, scan_pin)
    applications = merge_with_defaults(applications, lab_port_overrides(round_include))
    if migration_upgrade:
        applications = merge_with_defaults(applications, upgrade_applications())
    base_overrides = {
        "applications": applications,
        "users": {name: {"authorized_keys": [key]} for name, key in pubkeys.items()},
        "STORAGE_CONSTRAINED": host_storage_constrained(
            [app_id],
            round_variants,
            local_vantage="/",
            store_nodes=len(SWARM_NODES),
        ),
    }
    vars_payload = _bake_overrides(
        base_overrides=with_extra_vars(with_ip_flavor(base_overrides)),
        variant_payloads=variant_payloads,
    )

    rc = _provision(
        app_id=app_id,
        inv_dir=inv_dir,
        round_variants=round_variants,
        vars_payload=vars_payload,
    )
    if rc == 0:
        rc = _force_shared_db(inv_dir=inv_dir)
    if rc == 0:
        rc = _extend_inventory(
            app_id=app_id, inv_dir=inv_dir, round_variants=round_variants
        )
    if rc == 0:
        rc = write_mesh(inv_dir=inv_dir)
    if rc == 0:
        rc = _write_extras(extras_path=extras_path)
    return rc


def over_the_release(*, inv_dir: str, extras_path: str, upgrade: str) -> int:
    """Keep the inventory the release provisioned and write this commit's extras.

    Args:
        inv_dir: inventory directory of the round.
        extras_path: where the runtime extras land.
        upgrade: the commit or branch the release deployed from.

    Returns:
        The extras writer's exit code.

    Raises:
        SystemExit: the release left no inventory in ``inv_dir``.
    """
    if not Path(inv_dir, "devices.yml").is_file():
        raise SystemExit(
            f"swarm-matrix: the upgrade from {upgrade} found no inventory of the "
            f"release at {inv_dir}/devices.yml"
        )
    return _write_extras(extras_path=extras_path)
