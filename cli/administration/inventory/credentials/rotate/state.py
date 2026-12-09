from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from cli.administration.inventory.credentials.emit import ensure_map
from cli.administration.inventory.credentials.vault import (
    is_ruamel_vault,
    to_vault_block,
)
from utils.manager.credential_key import CREDENTIALS_KEY, ROTATION_KEY, SECRETS_KEY
from utils.manager.value_generator import UNDEFINED

from .apply import STEP_COMPLETE, STEP_START

if TYPE_CHECKING:
    from ruamel.yaml.comments import CommentedMap

    from utils.handler.vault import VaultHandler
    from utils.manager.value_generator import ValueGenerator

    from .schema import Credential

PHASE_STARTED = "started"
PHASE_COMPLETED = "completed"


class RotationError(RuntimeError):
    pass


def _secrets(document: CommentedMap, application_id: str) -> CommentedMap:
    applications = ensure_map(document, "applications")
    return ensure_map(ensure_map(applications, application_id), SECRETS_KEY)


def _parent(node: CommentedMap, dotted: str) -> tuple[CommentedMap, str]:
    *branches, leaf = dotted.split(".")
    for key in branches:
        node = ensure_map(node, key)
    return node, leaf


def _read(node: CommentedMap, dotted: str) -> Any:
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def credentials_node(document: CommentedMap, application_id: str) -> CommentedMap:
    """
    Args:
        document: the host_vars document.
        application_id: the role's application id.

    Returns:
        ``applications.<app>.secrets.credentials``, created if absent.
    """
    return ensure_map(_secrets(document, application_id), CREDENTIALS_KEY)


def stamp(document: CommentedMap, application_id: str, name: str) -> CommentedMap:
    """
    Args:
        document: the host_vars document.
        application_id: the role's application id.
        name: dotted credential path, kept as one key.

    Returns:
        ``applications.<app>.secrets.rotation.<name>``, created if absent.
    """
    rotation = ensure_map(_secrets(document, application_id), ROTATION_KEY)
    return ensure_map(rotation, name)


def read_stamp(document: CommentedMap, application_id: str, name: str) -> dict:
    """
    Args:
        document: the host_vars document.
        application_id: the role's application id.
        name: dotted credential path.

    Returns:
        A copy of the rotation record, empty when there is none.
    """
    rotation = _read(
        document, f"applications.{application_id}.{SECRETS_KEY}.{ROTATION_KEY}"
    )
    record = rotation.get(name) if isinstance(rotation, dict) else None
    return dict(record) if isinstance(record, dict) else {}


def start(
    document: CommentedMap,
    application_id: str,
    credential: Credential,
    *,
    vault_handler: VaultHandler,
    generator: ValueGenerator,
    now: datetime,
    backup: str,
    emergency: bool,
) -> None:
    """
    Args:
        document: the host_vars document, changed in place.
        application_id: the role's application id.
        credential: the credential being rotated.
        vault_handler: encrypts the new value, and a plain old one, in this
            process.
        generator: produces the new value from the schema's algorithm.
        now: UTC time recorded as ``last_rotated``.
        backup: file name of the safety copy taken before this change.
        emergency: drop the old value at once instead of keeping it.

    Raises:
        RotationError: nothing to rotate, an open rotation, or no generator.
    """
    if credential.refusal:
        raise RotationError(
            f"'{credential.name}' is not rotated here: {credential.refusal}"
        )
    credentials = credentials_node(document, application_id)
    current = _read(credentials, credential.name)
    if current in (None, ""):
        raise RotationError(
            f"'{credential.name}' has no value in the inventory yet; "
            "provision the inventory first, a first value is not a rotation"
        )
    record = stamp(document, application_id, credential.name)
    if record.get("phase") == PHASE_STARTED and not emergency:
        raise RotationError(
            f"a rotation of '{credential.name}' started {record.get('last_rotated')} "
            f"is still open; finish it with step={STEP_COMPLETE} first"
        )
    value = generator.generate_value(credential.algorithm)
    if value == UNDEFINED:
        raise RotationError(
            f"no generator for algorithm '{credential.algorithm}' of '{credential.name}'"
        )

    previous_parent, previous_leaf = _parent(credentials, credential.previous)
    previous_parent[previous_leaf] = (
        "" if emergency else to_vault_block(vault_handler, current, previous_leaf)
    )
    parent, leaf = _parent(credentials, credential.name)
    parent[leaf] = to_vault_block(vault_handler, value, leaf)

    record["phase"] = PHASE_STARTED
    record["last_rotated"] = now.isoformat(timespec="seconds")
    record["previous"] = credential.previous
    record["grace_until"] = (
        now if emergency else now + timedelta(days=credential.grace_days)
    ).isoformat(timespec="seconds")
    record["backup"] = backup
    record["emergency"] = emergency
    record["rolled_out"] = False


def mark_rolled_out(document: CommentedMap, application_id: str, name: str) -> None:
    """
    Args:
        document: the host_vars document, changed in place.
        application_id: the role's application id.
        name: dotted credential path whose last step reached the running role.
    """
    stamp(document, application_id, name)["rolled_out"] = True


def _mismatch(record: dict, credential: Credential) -> str:
    recorded = str(record.get("previous") or credential.previous)
    if recorded == credential.previous:
        return ""
    return (
        f"the open rotation of '{credential.name}' keeps the old value in "
        f"'{recorded}', but the role now declares '{credential.previous}'; "
        "restore that declaration, or move the value by hand, before going on"
    )


def complete(
    document: CommentedMap,
    application_id: str,
    credential: Credential,
    *,
    previous_declared: bool,
    now: datetime,
    backup: str,
    emergency: bool,
) -> None:
    """
    Args:
        document: the host_vars document, changed in place.
        application_id: the role's application id.
        credential: the credential whose rotation ends.
        previous_declared: the schema declares the previous slot itself, so it
            is emptied instead of removed and the next provision leaves it be.
        now: UTC time checked against the grace window.
        backup: file name of the safety copy taken before this change.
        emergency: end the window before it is over.

    Raises:
        RotationError: no open rotation, or the window is still running.
    """
    record = stamp(document, application_id, credential.name)
    if record.get("phase") != PHASE_STARTED:
        raise RotationError(
            f"no open rotation of '{credential.name}'; run step={STEP_START} first"
        )
    grace_until = datetime.fromisoformat(str(record["grace_until"]))
    if grace_until.tzinfo is None:
        grace_until = grace_until.replace(tzinfo=UTC)
    mismatch = _mismatch(record, credential)
    if mismatch:
        raise RotationError(mismatch)
    if now < grace_until and not emergency:
        left = grace_until - now
        raise RotationError(
            f"the old value of '{credential.name}' stays in '{credential.previous}' "
            f"until {grace_until.isoformat()} ({left.days} day(s) left). "
            "Pass emergency=true only if the old value leaked."
        )
    credentials = credentials_node(document, application_id)
    parent, leaf = _parent(credentials, credential.previous)
    if previous_declared:
        parent[leaf] = ""
    else:
        parent.pop(leaf, None)
    record["phase"] = PHASE_COMPLETED
    record["completed"] = now.isoformat(timespec="seconds")
    record["backup"] = backup
    record["emergency"] = emergency
    record["rolled_out"] = False


def _digest(vault_handler: VaultHandler, value: Any) -> bytes:
    return hashlib.sha256(vault_handler.decrypt_string(str(value)).encode()).digest()


def _unchecked(current: Any, record: dict, credential: Credential) -> str:
    if not is_ruamel_vault(current):
        return f"'{credential.name}' has no vault-encrypted value in the inventory"
    if not record:
        return f"'{credential.name}' was never rotated with this command"
    if record.get("phase") == PHASE_STARTED:
        return _mismatch(record, credential)
    return ""


def _grace_problems(
    record: dict,
    credential: Credential,
    current_digest: bytes,
    previous_digest: bytes | None,
) -> list[str]:
    if previous_digest is None:
        if record.get("emergency"):
            return []
        return [f"'{credential.previous}' lost the old value the grace window keeps"]
    if hmac.compare_digest(current_digest, previous_digest):
        return [f"'{credential.name}' still equals its previous value"]
    return []


def _phase_problems(
    record: dict,
    credential: Credential,
    previous: Any,
    current_digest: bytes,
    previous_digest: bytes | None,
) -> list[str]:
    phase = record.get("phase")
    found = (
        _grace_problems(record, credential, current_digest, previous_digest)
        if phase == PHASE_STARTED
        else []
    )
    if phase == PHASE_COMPLETED and previous not in (None, ""):
        found.append(
            f"'{credential.previous}' still holds the old value after complete"
        )
    if record.get("rolled_out") is False:
        step = STEP_START if phase == PHASE_STARTED else STEP_COMPLETE
        found.append(
            f"the last change of '{credential.name}' never reached the running "
            f"role; run step={step} again to roll it out"
        )
    return found


def problems(
    document: CommentedMap,
    application_id: str,
    credential: Credential,
    *,
    vault_handler: VaultHandler,
) -> list[str]:
    """
    Args:
        document: the host_vars document.
        application_id: the role's application id.
        credential: the credential checked.
        vault_handler: decrypts both values to compare their digests.

    Returns:
        One plain-words line per problem; empty when the inventory is consistent.
    """
    credentials = _read(
        document, f"applications.{application_id}.{SECRETS_KEY}.{CREDENTIALS_KEY}"
    )
    current = _read(credentials, credential.name) if credentials else None
    record = read_stamp(document, application_id, credential.name)
    unchecked = _unchecked(current, record, credential)
    if unchecked:
        return [unchecked]

    from ansible.errors import AnsibleError

    previous = _read(credentials, credential.previous)
    try:
        current_digest = _digest(vault_handler, current)
        previous_digest = (
            _digest(vault_handler, previous) if is_ruamel_vault(previous) else None
        )
    except AnsibleError:
        return [f"'{credential.name}' does not decrypt with this vault password"]
    return _phase_problems(
        record, credential, previous, current_digest, previous_digest
    )
