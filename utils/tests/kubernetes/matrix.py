"""Deploy one variant of an application onto the k3s lab, then deploy it again
as an update.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cli.administration.deploy.development.deploy.run import pin_deploy_image
from cli.administration.deploy.development.inventory import (
    _bake_overrides,
    _resolve_variant_payloads,
    plan_dev_inventory_matrix,
)
from cli.administration.deploy.development.variant_select import (
    add_variant_args,
    apply_variant_filter,
)
from cli.meta.runtime import detect_runtime
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.tests.kubernetes import customer
from utils.tests.swarm.consumer import KUBERNETES_BESIDE, named_consumer
from utils.tests.swarm.derive_includes import variant_scope
from utils.tests.swarm.extend_inventory import DOCKER_VARS
from utils.tests.swarm.extra_vars import with_extra_vars
from utils.tests.swarm.run import run_step
from utils.tests.swarm.shape import TOPOLOGY_KEY, node_addresses, node_shape

if TYPE_CHECKING:
    from collections.abc import Mapping

ROLES_DIR = str(PROJECT_ROOT / "roles")
PROVISION = (
    PROJECT_ROOT / "scripts/tests/deploy/swarm/routine/02_provision_inventory.sh"
)
PODS_PLAYBOOK = "playbook-lab-kubernetes.yml"
PROOF_APP = "svc-ai-tika"
BACKUP_PLAYBOOK = "playbook-lab-kubernetes-backup.yml"
DATABASE_PLAYBOOK = "playbook-lab-kubernetes-database.yml"
BACKUP_APP = "svc-bkp-kubernetes-2-local"
OUTSIDE = Path("outside/devices.yml")


def lab_variables(env: Mapping[str, str]) -> dict[str, Any]:
    """Return what the lab lays over the development inventory.

    Args:
        env: environment carrying the lab topology.
    """
    return {
        "RUNTIME": detect_runtime(),
        "NETWORK_CONTAINER_BRIDGE_RESOLVER": True,
        "networks": {
            "internet": {
                "ip4": env["INFINITO_SWARM_MGR_IP"],
                "ip6": "::1",
                "dns": "{{ NETWORK_PUBLIC_DNS_RESOLVERS | first }}",
            }
        },
    }


def join_nodes(devices: Path, env: Mapping[str, str]) -> None:
    """Put every node of the lab into the groups of the cluster.

    Args:
        devices: the provisioned inventory, extended in place. The backup host is
            no part of the cluster and gets its own inventory in a folder beside it.
        env: environment carrying the lab topology.
    """
    prefix = f"{env['SWARM_NAME']}-"
    servers, _agents = node_shape(env, env[TOPOLOGY_KEY], prefix=prefix)
    addresses = node_addresses(env, env[TOPOLOGY_KEY], prefix=prefix)
    inventory = load_yaml_any(str(devices))
    inventory["all"]["children"] |= {
        "svc-k3s-member": {
            "hosts": {
                host: {
                    **DOCKER_VARS,
                    "k3s_node_ip": address,
                    "k3s_public_ip": address,
                }
                for host, address in addresses.items()
            }
        },
        "svc-k3s-server": {"hosts": {host: dict(DOCKER_VARS) for host in servers}},
    }
    dump_yaml(str(devices), inventory)
    outside = devices.parent / OUTSIDE
    outside.parent.mkdir(exist_ok=True)
    hosts = {env["BACKUP_NODE"]: dict(DOCKER_VARS)}
    dump_yaml(str(outside), {"all": {"children": {"lab-outside": {"hosts": hosts}}}})


def provision(app_id: str, inv_dir: str, variants: dict[str, int]) -> int:
    """Write the inventory of the round.

    Args:
        app_id: the round's primary application.
        inv_dir: inventory directory of the round.
        variants: the round's ``{app_id: variant_index}`` map.
    """
    payload = _bake_overrides(
        base_overrides=with_extra_vars(lab_variables(os.environ)),
        variant_payloads=_resolve_variant_payloads(
            roles_dir=ROLES_DIR,
            include=variant_scope(app_id, variants=variants),
            active_variants=variants,
        ),
    )
    rc = run_step(
        ["bash", str(PROVISION)],
        env={
            **os.environ,
            "INFINITO_INVENTORY_DIR": inv_dir,
            "INFINITO_APP_VARIANTS": json.dumps(variants, sort_keys=True),
            "INFINITO_VARS_PAYLOAD": json.dumps(payload),
        },
        label=f"provision inventory ({inv_dir})",
    )
    if rc == 0:
        join_nodes(Path(inv_dir) / "devices.yml", os.environ)
    return rc


def play(inv_dir: str, playbook: str, given: Mapping[str, str], *, label: str) -> int:
    """Play a proof on the lab cluster.

    Args:
        inv_dir: inventory directory of the round.
        playbook: the playbook of the proof.
        given: its variables.
        label: name of the step.
    """
    return run_step(
        [
            "ansible-playbook",
            "-i",
            f"{inv_dir}/devices.yml",
            "-i",
            f"{inv_dir}/{OUTSIDE}",
            "--vault-password-file",
            f"{inv_dir}/.password",
            "-e",
            json.dumps(given),
            playbook,
        ],
        env=os.environ.copy(),
        label=label,
    )


def deploy(
    app_id: str, inv_dir: str, variant: int, *, update: bool, label: str = ""
) -> int:
    """Run one deploy of the round.

    Args:
        app_id: the round's primary application.
        inv_dir: inventory directory of the round.
        variant: variant index of the round.
        update: run it as the update pass.
        label: name of the step; empty names the pass.
    """
    env = os.environ.copy()
    pin_deploy_image(env)
    return run_step(
        [
            "python3",
            "-m",
            "cli.administration.deploy.dedicated",
            f"{inv_dir}/devices.yml",
            "-p",
            f"{inv_dir}/.password",
            "--skip-build",
            "--skip-pull",
            "--skip-cleanup",
            "--skip-backup",
            "-e",
            json.dumps(
                {
                    "VARIANT_INDEX": variant,
                    "PRIMARY_APPS": [app_id],
                    "DEPLOY_IS_UPDATE": update,
                }
            ),
        ],
        env=env,
        label=label or ("update pass" if update else "initial pass"),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="utils.tests.kubernetes.matrix", description=__doc__
    )
    add_variant_args(parser, action="deploy")
    parser.add_argument(
        "--proof-app",
        action="store_true",
        help="Print the app whose round tries the cluster itself, and deploy nothing.",
    )
    args = parser.parse_args(argv)
    if args.proof_app:
        print(PROOF_APP)
        return 0
    app_id = os.environ["APP_ID"]
    plan = apply_variant_filter(
        plan_dev_inventory_matrix(
            roles_dir=ROLES_DIR,
            primary_apps=[app_id],
            base_inventory_dir=os.environ["INFINITO_INVENTORY_DIR"],
        ),
        args,
    )
    if len(plan) != 1:
        raise SystemExit(
            f"kubernetes-matrix: {app_id} has {len(plan)} variants to deploy; pin one "
            "with --variant, because nothing removes the one before from the cluster"
        )
    variant, inv_dir, variants, *_ = plan[0]
    inv_dir = inv_dir.rstrip("/")
    rc = (
        provision(app_id, inv_dir, variants)
        or deploy(app_id, inv_dir, variant, update=False)
        or deploy(app_id, inv_dir, variant, update=True)
    )
    if not rc and app_id == BACKUP_APP:
        beside = named_consumer(app_id) or KUBERNETES_BESIDE[app_id]
        given = {"KUBERNETES_KEPT_APP": beside}
        if beside == KUBERNETES_BESIDE[app_id]:
            return play(
                inv_dir,
                BACKUP_PLAYBOOK,
                given,
                label="save an app, change it and bring it back",
            )
        return (
            play(
                inv_dir,
                DATABASE_PLAYBOOK,
                {**given, "KUBERNETES_DATABASE_STEP": "lose"},
                label="save a database and lose its engine",
            )
            or deploy(
                app_id,
                inv_dir,
                variant,
                update=False,
                label="deploy into the empty engine",
            )
            or play(
                inv_dir,
                DATABASE_PLAYBOOK,
                {**given, "KUBERNETES_DATABASE_STEP": "refill"},
                label="bring the database back",
            )
        )
    if rc or app_id != PROOF_APP:
        return rc
    return play(
        inv_dir, PODS_PLAYBOOK, {}, label="try the pods of the proxy and the app"
    ) or deploy(
        app_id,
        customer.prove(app_id, inv_dir),
        variant,
        update=False,
        label="deploy with the account of a customer",
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
