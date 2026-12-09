from __future__ import annotations

import argparse
import contextlib
import fcntl
import os
import shlex
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from cli.administration.inventory.credentials.reset.cli import backup_host_vars
from cli.administration.inventory.provision.project import detect_project_root
from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.handler.vault import VaultHandler
from utils.manager.value_generator import ValueGenerator

from . import apply, state
from .schema import load_role

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from ruamel.yaml.comments import CommentedMap

    from .schema import Credential, Role


class Guide:
    """
    Args:
        assume_yes: answer every question with yes, for scripted callers.
        ask: reads one answer; ``input`` unless a test replaces it.
    """

    def __init__(self, *, assume_yes: bool, ask: Callable[[str], str] = input):
        self.assume_yes = assume_yes
        self.ask = ask

    def say(self, text: str) -> None:
        print(text, flush=True)

    def confirm(self, question: str) -> bool:
        if self.assume_yes:
            self.say(f"{question} [yes, assumed]")
            return True
        return self.ask(f"{question} [y/N] ").strip().lower() in ("y", "yes")

    def stop(self, recovery: list[str]) -> int:
        for line in recovery:
            self.say(line)
        return 1


@dataclass(frozen=True)
class Rotation:
    """
    Args:
        guide: talks with the operator.
        role: the role that declares the credential.
        credential: the credential rotated.
        paths: the host_vars, password and inventory files.
        target: where the rollout runs.
    """

    guide: Guide
    role: Role
    credential: Credential
    paths: dict[str, Path]
    target: apply.Target


@contextlib.contextmanager
def _locked(directory: Path) -> Iterator[None]:
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Rotate one credential a role declares in meta/secrets.yml: "
            "list, start (new value, old one kept for a grace window), "
            "complete (old value revoked), verify."
        )
    )
    parser.add_argument("--inventory-dir", required=True, help="Inventory directory.")
    parser.add_argument("--role", required=True, help="Role directory name.")
    parser.add_argument("--step", required=True, choices=apply.STEPS)
    parser.add_argument("--name", default="", help="Credential, dotted. Not for list.")
    parser.add_argument(
        "--host", default="localhost", help="Host whose host_vars file holds it."
    )
    parser.add_argument(
        "--inventory-file",
        default=None,
        help="Inventory Ansible reads. Default: <inventory-dir>/devices.yml",
    )
    parser.add_argument(
        "--vault-password-file",
        default=None,
        help="Vault password file. Default: <inventory-dir>/.password",
    )
    parser.add_argument(
        "--emergency",
        action="store_true",
        help="The old value leaked: start without a grace window, complete before it ends.",
    )
    parser.add_argument(
        "--yes", action="store_true", help="Answer every question with yes."
    )
    return parser


def _list(guide: Guide, role: Role, document: CommentedMap, blocked: str) -> int:
    guide.say(f"Credentials {role.directory.name} declares:")
    for credential in role.credentials.values():
        record = state.read_stamp(document, role.application_id, credential.name)
        status = credential.refusal or (
            f"rotatable, {record.get('phase') or 'never rotated'}"
            + (f" {record['last_rotated']}" if record.get("last_rotated") else "")
        )
        guide.say(f"  {credential.name} ({credential.algorithm}): {status}")
    guide.say(
        "Role hook: "
        + (
            str(role.hook)
            if role.hook
            else "none, the default redeploy and probe apply"
        )
    )
    if blocked:
        guide.say(f"Blocked: {blocked}.")
    guide.say("done")
    return 0


def _run_actions(
    guide: Guide, actions: list[apply.Action], cwd: Path, recovery: list[str]
) -> int:
    for number, action in enumerate(actions, start=1):
        guide.say(f"Next ({number}/{len(actions)}): I will {action.purpose}.")
        guide.say(f"    {action.command}")
        if not guide.confirm("Run it now?"):
            guide.say("Stopped before this run. The inventory change above stays.")
            return guide.stop(recovery)
        if apply.run(action, cwd) != 0:
            guide.say(f"This run failed: {action.purpose}.")
            return guide.stop(recovery)
    return 0


def _recovery(
    emergency: bool, backup: Path, host_vars: Path, target: apply.Target, role: Role
) -> list[str]:
    if emergency:
        return [
            "The new value stays in the inventory; restoring the safety copy would bring the leaked value back.",
            "To retry its rollout, run the same command again without emergency=true.",
        ]
    return [
        "To undo everything this run changed, run exactly:",
        f"    {shlex.join(['cp', str(backup), str(host_vars)])}",
        f"    {apply.redeploy(target, role).command}",
    ]


def _recorded_backup(record: dict, host_vars: Path) -> Path:
    return host_vars.with_name(str(record.get("backup") or "<safety copy>"))


def _rolled_out(paths: dict[str, Path], role: Role, credential: Credential) -> None:
    with _locked(paths["host_vars"].parent):
        document = load_document(paths["host_vars"])
        state.mark_rolled_out(document, role.application_id, credential.name)
        dump_document(paths["host_vars"], document)


def _roll_out(rotation: Rotation, step: str, recovery: list[str]) -> int:
    failed = _run_actions(
        rotation.guide,
        apply.plan(rotation.target, rotation.role, rotation.credential, step),
        rotation.target.project_root,
        recovery,
    )
    if failed:
        return failed
    _rolled_out(rotation.paths, rotation.role, rotation.credential)
    return _verify(
        rotation.guide,
        rotation.role,
        rotation.credential,
        rotation.paths,
        rotation.target,
        recovery,
    )


def _resume(rotation: Rotation, record: dict, step: str) -> int:
    host_vars = rotation.paths["host_vars"]
    rotation.guide.say(
        f"The {step} of '{rotation.credential.name}' recorded "
        f"{record.get('completed' if step == apply.STEP_COMPLETE else 'last_rotated')} "
        "is already in the inventory. I will not change it again; I will roll it "
        "out again."
    )
    recovery = _recovery(
        bool(record.get("emergency")),
        _recorded_backup(record, host_vars),
        host_vars,
        rotation.target,
        rotation.role,
    )
    return _roll_out(rotation, step, recovery)


def _warn_leaked(guide: Guide, host_vars: Path, copies: list[Path]) -> None:
    for copy in copies:
        guide.say(
            f"The safety copy {copy} holds the leaked old value. "
            "Delete it once the rotation is done:"
        )
        guide.say(f"    {shlex.join(['rm', str(copy)])}")
    guide.say(
        f"Older {host_vars.name}.*.backup files next to it may hold it too; "
        "delete those you no longer need."
    )


def _resumable(
    step: str, emergency: bool, record: dict, credential: Credential
) -> bool:
    if credential.refusal:
        return False
    if step == apply.STEP_START:
        return record.get("phase") == state.PHASE_STARTED and not emergency
    return (
        step == apply.STEP_COMPLETE
        and record.get("phase") == state.PHASE_COMPLETED
        and record.get("rolled_out") is False
    )


def _announce(
    guide: Guide, host_vars: Path, credential: Credential, step: str, emergency: bool
) -> None:
    if step != apply.STEP_START:
        guide.say(
            f"Next: I will copy {host_vars} to a safety file and remove the old value "
            f"'{credential.previous}', so only the new one stays valid."
        )
        return
    keep = (
        "drop the old value at once (emergency)"
        if emergency
        else f"keep the old value in the inventory as '{credential.previous}' "
        f"for {credential.grace_days} day(s). The service still accepts the old "
        "value after the redeploy only if the role reads that slot"
    )
    guide.say(
        f"Next: I will copy {host_vars} to a safety file, create a new value for "
        f"'{credential.name}' inside the inventory (vault-encrypted, never shown) "
        f"and {keep}."
    )


def _apply_step(
    rotation: Rotation, args: argparse.Namespace, document: CommentedMap, backup: str
) -> None:
    now = datetime.now(UTC)
    if args.step == apply.STEP_START:
        state.start(
            document,
            rotation.role.application_id,
            rotation.credential,
            vault_handler=VaultHandler(str(rotation.paths["password"])),
            generator=ValueGenerator(unmasked=True),
            now=now,
            backup=backup,
            emergency=args.emergency,
        )
    else:
        state.complete(
            document,
            rotation.role.application_id,
            rotation.credential,
            previous_declared=rotation.credential.previous in rotation.role.credentials,
            now=now,
            backup=backup,
            emergency=args.emergency,
        )


def _change(rotation: Rotation, args: argparse.Namespace) -> int:
    guide = rotation.guide
    host_vars = rotation.paths["host_vars"]
    record = state.read_stamp(
        load_document(host_vars),
        rotation.role.application_id,
        rotation.credential.name,
    )
    if _resumable(args.step, args.emergency, record, rotation.credential):
        return _resume(rotation, record, args.step)
    _announce(guide, host_vars, rotation.credential, args.step, args.emergency)
    if not guide.confirm("Change the inventory now?"):
        guide.say("Stopped. Nothing changed.")
        return 1

    with _locked(host_vars.parent):
        document = load_document(host_vars)
        backup = backup_host_vars(host_vars)
        try:
            _apply_step(rotation, args, document, backup.name)
        except state.RotationError as error:
            backup.unlink()
            guide.say(f"Stopped, nothing changed: {error}")
            return 1
        dump_document(host_vars, document)
    guide.say(f"Inventory changed. Safety copy: {backup}")
    if args.emergency:
        opened = record.get("phase") == state.PHASE_STARTED and record.get("backup")
        _warn_leaked(
            guide,
            host_vars,
            [backup, *([_recorded_backup(record, host_vars)] if opened else [])],
        )

    recovery = _recovery(
        args.emergency, backup, host_vars, rotation.target, rotation.role
    )
    return _roll_out(rotation, args.step, recovery)


def _verify(
    guide: Guide,
    role: Role,
    credential: Credential,
    paths: dict[str, Path],
    target: apply.Target,
    recovery: list[str],
) -> int:
    guide.say(
        f"Next: I will check the inventory entry of '{credential.name}' without showing it."
    )
    found = state.problems(
        load_document(paths["host_vars"]),
        role.application_id,
        credential,
        vault_handler=VaultHandler(str(paths["password"])),
    )
    for problem in found:
        guide.say(f"Problem: {problem}")
    if found:
        return guide.stop(recovery)
    guide.say("The inventory entry is consistent.")
    failed = _run_actions(
        guide,
        apply.plan(target, role, credential, apply.STEP_VERIFY),
        target.project_root,
        recovery,
    )
    if failed:
        return failed
    record = state.read_stamp(
        load_document(paths["host_vars"]), role.application_id, credential.name
    )
    if record.get("phase") == state.PHASE_STARTED:
        guide.say(
            f"done. The old value stays in the inventory as '{credential.previous}' "
            f"until {record.get('grace_until')}; the service accepts it only if the "
            "role reads that slot. Then run the same command with step=complete."
        )
    else:
        guide.say("done.")
    return 0


def _paths(args: argparse.Namespace) -> dict[str, Path]:
    inventory_dir = Path(args.inventory_dir).resolve()
    paths = {
        "host_vars": inventory_dir / "host_vars" / f"{args.host}.yml",
        "password": Path(args.vault_password_file).resolve()
        if args.vault_password_file
        else inventory_dir / ".password",
        "inventory": Path(args.inventory_file).resolve()
        if args.inventory_file
        else inventory_dir / "devices.yml",
    }
    for label, path in paths.items():
        if not path.exists():
            raise SystemExit(f"No {label} file: {path}")
    if paths["inventory"].parent != inventory_dir:
        raise SystemExit(
            f"The inventory file {paths['inventory']} lies outside {inventory_dir}, "
            f"so Ansible would read another host_vars than {paths['host_vars']}; "
            "pass an inventory file directly inside --inventory-dir"
        )
    return paths


def main(argv: list[str] | None = None, *, ask: Callable[[str], str] = input) -> int:
    args = _parser().parse_args(argv)
    if args.step != apply.STEP_LIST and not args.name:
        raise SystemExit(f"--name is required for step {args.step}; see step=list")

    paths = _paths(args)
    project_root = detect_project_root(Path(__file__).resolve())
    role = load_role(project_root / "roles", args.role)
    guide = Guide(assume_yes=args.yes, ask=ask)
    blocked = role.unverifiable(swarm=apply.swarm_mode(paths["inventory"]))
    if args.step == apply.STEP_LIST:
        return _list(guide, role, load_document(paths["host_vars"]), blocked)

    credential = role.credential(args.name)
    if blocked:
        guide.say(f"Stopped, nothing changed: {blocked}.")
        return 1
    target = apply.Target(
        project_root=project_root,
        inventory_file=paths["inventory"],
        host=args.host,
        vault_password_file=paths["password"],
    )
    if args.step == apply.STEP_VERIFY:
        return _verify(guide, role, credential, paths, target, [])
    rotation = Rotation(
        guide=guide, role=role, credential=credential, paths=paths, target=target
    )
    return _change(rotation, args)
