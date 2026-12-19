from __future__ import annotations

import itertools
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any, NamedTuple

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE, ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from pathlib import Path

RULE_BLOCK_MIN = 101000
RULE_BLOCK_MAX = 118999
RULE_BLOCK_SIZE = 100
DOCKER_RULE_OFFSETS = {"oom": 96, "healthcheck": 97, "swarm": 98, "compose": 99}
APP_RULE_LIMIT = min(DOCKER_RULE_OFFSETS.values())
BASE_RULE_MIN = 100100
BASE_RULE_MAX = 100999
SELFTEST_TAG = "infinito-selftest"
DEPLOY_TAG = "infinito-deploy"
FIM_TAG = "infinito-fim"
WATCH_TAG = "infinito-wazuh-watch"
GIT_SETTINGS_TAG = "infinito-git-settings"
DEPLOYED_CODE_TAG = "infinito-deployed-code"
OWN_TAGS = (
    SELFTEST_TAG,
    DEPLOY_TAG,
    FIM_TAG,
    WATCH_TAG,
    GIT_SETTINGS_TAG,
    DEPLOYED_CODE_TAG,
)
JOURNALD_PROGRAM = "systemd-journald"
JOURNALD_DECODER = "systemd"
SAMPLE_PROGRAMS = (*OWN_TAGS, JOURNALD_PROGRAM)
SYSTEM_TAGS = ("sshd", "sshd-session", "sudo")
CONTAINER_COMM = "dockerd"
RESERVED_TAGS = (*OWN_TAGS, JOURNALD_PROGRAM, *SYSTEM_TAGS, CONTAINER_COMM)
PROVIDER_ENTITY = "wazuh"
MANAGER_ROLE = "web-app-wazuh"
HTTP_CANARY_RULE_VAR = "WAZUH_HTTP_CANARY_RULE_ID"
SERVICE_KEY = "wazuh"
OPT_OUT_REASON_KEY = "reason"
CANARY_KEY = "canary"
AGENT_ROLE = "sys-svc-wazuh-agent"
AGENT_COLLECT_ALL_KEY = "services.svc-wazuh-agent.collection.all_apps"
RULESET_KINDS = ("decoders", "rules")
SAMPLES_FILE = "samples.yml"
PROBES_FILE = "secret_probes.yml"
AGENT_ID = "001"
AGENT_TIME_RECONNECT = 60
AGENT_ACTIVE_RECONNECTS = 3
GIT_SETTINGS_RULE_IDS = {
    "run": 100160,
    "drift": 100161,
    "pull_request_target": 100162,
    "failed": 100163,
    "unsupported": 100164,
}
DEPLOYED_CODE_RULE_IDS = {
    "run": 100170,
    "unverified": 100171,
    "unmerged": 100172,
    "modified": 100173,
    "failed": 100174,
}
_SAMPLE_KEYS = frozenset({"log", "rule", "level"})


class _SampleScope(NamedTuple):
    allowed: range
    correlation: dict[int, bool]
    programs: tuple[str, ...]
    shared_rules: tuple[int, ...]


def wazuh_dir(roles_dir: Path, role: str) -> Path:
    """
    Args:
        roles_dir: the directory holding every role.
        role: the role id.

    Returns:
        The directory of the role's Wazuh rule, decoder and sample files.
    """
    return roles_dir / role / "files" / SERVICE_KEY


def ruleset_file(directory: Path, kind: str) -> Path:
    """
    Args:
        directory: the role's ``wazuh_dir``.
        kind: one of ``RULESET_KINDS``.

    Returns:
        The role's rule or decoder file.
    """
    return directory / f"{kind}.xml"


def _wazuh_config(application: dict[str, Any]) -> dict[str, Any] | None:
    services = application.get("services") or {}
    config = services.get(SERVICE_KEY) if isinstance(services, dict) else None
    return config if isinstance(config, dict) else None


def decoder_name(entity: str) -> str:
    """
    Args:
        entity: the role's entity name.

    Returns:
        The base parent decoder name of the app.
    """
    return f"infinito-{entity}"


def runs_containers(roles_dir: Path, role: str) -> bool:
    """
    Args:
        roles_dir: the directory holding every role.
        role: the role id, which is also its journald tag.

    Returns:
        Whether the role renders a compose file, so its containers log to
        journald.
    """
    return (roles_dir / role / ROLE_FILE_TEMPL_COMPOSE).is_file()


def opted_out(enabled: Any) -> bool:
    """
    Args:
        enabled: the value as written or as rendered; absent means collected.

    Returns:
        Whether a ``services.wazuh.enabled`` value switches collection off.
    """
    return enabled is False or (
        isinstance(enabled, str) and enabled.strip().lower() == "false"
    )


def docker_rule_ids(rule_block: int) -> dict[str, int]:
    """
    Args:
        rule_block: the app's ``services.wazuh.rule_block``.

    Returns:
        ``{oom, healthcheck, swarm, compose}`` rule IDs at the top of the block,
        the central Docker attribution rules of the app.
    """
    return {kind: rule_block + offset for kind, offset in DOCKER_RULE_OFFSETS.items()}


def load_secret_probes(path: Path) -> list[dict[str, Any]]:
    """
    Args:
        path: the role's ``files/wazuh/secret_probes.yml``; absent means none.

    Returns:
        The probes of check I of the Wazuh CLI test in file order, each
        ``{secret, path}`` and optionally ``data``, ``headers`` and ``referer``.
    """
    return list(load_yaml_any(str(path), default_if_missing=[]) or [])


def load_samples(path: Path) -> list[dict[str, Any]]:
    """
    Args:
        path: the role's ``files/wazuh/samples.yml``; absent means no samples.

    Returns:
        ``[{lines, rule, level}]`` in file order with ``log`` normalised to a
        list of lines, plus ``program`` where the sample names one (only the
        Wazuh role's own-tag samples do).
    """
    samples = load_yaml_any(str(path), default_if_missing=[]) or []
    return [
        {
            "lines": [sample["log"]]
            if isinstance(sample["log"], str)
            else list(sample["log"]),
            "rule": sample["rule"],
            "level": sample["level"],
            **({"program": sample["program"]} if "program" in sample else {}),
        }
        for sample in samples
    ]


def _parse(path: Path) -> ET.Element:
    return ET.fromstring(f"<root>{read_text(str(path))}</root>")  # noqa: S314 - parses this repository's own rule files, never external input


def _ids(value: str | None) -> list[int]:
    return [int(part) for part in re.split(r"[,\s]+", value or "") if part]


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_correlation(rule: ET.Element) -> bool:
    return (
        rule.get("frequency") is not None
        or rule.find("if_matched_sid") is not None
        or rule.find("if_matched_group") is not None
    )


def _rule_errors(
    role: str, entity: str, start: int, rule_id: int, rule: ET.Element
) -> list[str]:
    errors: list[str] = []
    block = range(start, start + RULE_BLOCK_SIZE)
    if rule_id == start or rule_id not in block:
        errors.append(
            f"{role}: rule id {rule_id} is outside {start + 1}-{block[-1]}; "
            f"{start} is the central parent rule"
        )
    elif rule_id >= start + APP_RULE_LIMIT:
        errors.append(
            f"{role}: rule id {rule_id} is reserved; {start + APP_RULE_LIMIT}-{block[-1]} "
            "hold the central Docker attribution rules"
        )
    parents = _ids(rule.findtext("if_sid")) + _ids(rule.findtext("if_matched_sid"))
    if not parents:
        errors.append(
            f"{role}: rule {rule_id} has no if_sid or if_matched_sid, "
            f"so it is not scoped on the {entity} tag"
        )
    errors.extend(
        f"{role}: rule {rule_id} chains to {parent} outside its block {start}-{block[-1]}"
        for parent in parents
        if parent not in block
    )
    return errors


def _rules_errors(
    role: str, entity: str, start: int, rules: list[ET.Element]
) -> tuple[list[str], dict[int, bool]]:
    errors: list[str] = []
    correlation: dict[int, bool] = {}
    for rule in rules:
        raw_id = (rule.get("id") or "").strip()
        if not raw_id.isdigit():
            errors.append(f"{role}: a rule has no numeric id (id={raw_id!r})")
            continue
        rule_id = int(raw_id)
        if rule_id in correlation:
            errors.append(f"{role}: rule id {rule_id} is defined twice")
        correlation[rule_id] = _is_correlation(rule)
        errors.extend(_rule_errors(role, entity, start, rule_id, rule))
    return errors, correlation


def _decoder_errors(role: str, entity: str, directory: Path) -> list[str]:
    decoders_path = ruleset_file(directory, "decoders")
    if not decoders_path.is_file():
        return []
    try:
        decoders = _parse(decoders_path).iter("decoder")
    except ET.ParseError as exc:
        return [f"{decoders_path}: not parseable: {exc}"]
    return [
        f"{role}: decoder '{decoder.get('name')}' needs <parent>{decoder_name(entity)}</parent>"
        for decoder in decoders
        if (decoder.findtext("parent") or "").strip() != decoder_name(entity)
    ]


def _file_errors(
    role: str, entity: str, start: int, directory: Path
) -> tuple[list[str], dict[int, bool]]:
    errors: list[str] = []
    correlation: dict[int, bool] = {}
    rules_path = ruleset_file(directory, "rules")
    if rules_path.is_file():
        try:
            rules = list(_parse(rules_path).iter("rule"))
        except ET.ParseError as exc:
            return [f"{rules_path}: not parseable: {exc}"], correlation
        errors, correlation = _rules_errors(role, entity, start, rules)
    return [*errors, *_decoder_errors(role, entity, directory)], correlation


def _single_line(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value.strip() != ""
        and "\n" not in value
        and "\r" not in value
    )


def _shape_error(where: str, sample: Any, programs: tuple[str, ...]) -> str | None:
    keys = set(sample) if isinstance(sample, dict) else None
    if keys == _SAMPLE_KEYS or (programs and keys == _SAMPLE_KEYS | {"program"}):
        return None
    return f"{where}: needs exactly the keys log, rule, level" + (
        ", and optionally program" if programs else ""
    )


def _log_errors(where: str, log: Any, correlated: bool) -> list[str]:
    if not isinstance(log, list):
        if _single_line(log):
            return []
        return [f"{where}: log must be a single non-empty line or a list of them"]
    errors: list[str] = []
    if len(log) < 2:
        errors.append(f"{where}: a log list needs at least 2 lines")
    if not correlated:
        errors.append(
            f"{where}: a log list is only allowed for a correlation rule "
            "(frequency, if_matched_sid, if_matched_group)"
        )
    if not all(_single_line(line) for line in log):
        errors.append(f"{where}: every log line must be a single non-empty line")
    return errors


def _one_sample_errors(
    where: str, sample: Any, scope: _SampleScope
) -> tuple[list[str], int | None]:
    shape = _shape_error(where, sample, scope.programs)
    if shape is not None:
        return [shape], None
    errors: list[str] = []
    if "program" in sample and sample["program"] not in scope.programs:
        errors.append(f"{where}: program must be one of {', '.join(scope.programs)}")
    if not _is_int(sample["level"]):
        errors.append(f"{where}: level must be an integer")
    rule = sample["rule"]
    if not _is_int(rule) or (
        rule not in scope.allowed and rule not in scope.shared_rules
    ):
        allowed = scope.allowed
        errors.append(f"{where}: rule {rule} is outside {allowed[0]}-{allowed[-1]}")
        return errors, None
    correlated = scope.correlation.get(rule) is True
    return [*errors, *_log_errors(where, sample["log"], correlated)], rule


def _sample_errors(role: str, directory: Path, scope: _SampleScope) -> list[str]:
    path = directory / SAMPLES_FILE
    samples = load_yaml_any(str(path), default_if_missing=[]) or []
    if not isinstance(samples, list):
        return [f"{path}: must be a list of {{log, rule, level}}"]
    errors: list[str] = []
    covered: set[int] = set()
    for index, sample in enumerate(samples):
        sample_errors, rule = _one_sample_errors(
            f"{role}: sample {index + 1}", sample, scope
        )
        errors.extend(sample_errors)
        if rule is not None:
            covered.add(rule)
    errors.extend(
        f"{role}: rule {rule_id} has no sample"
        for rule_id in sorted(set(scope.correlation) - covered)
    )
    return errors


def tag_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """
    Args:
        applications: role id to merged application defaults.
        roles_dir: the directory holding every role.

    Returns:
        One message per collected role whose journald tag, its
        ``application_id``, is one of the ``RESERVED_TAGS`` or contains the
        name Wazuh's default ``systemd`` decoder claims, or whose entity, and
        so its decoder, it shares with another collected role. A role is
        collected when it renders a compose file and does not switch Wazuh
        off with ``services.wazuh.enabled: false``.
    """
    owners: dict[str, list[str]] = {}
    errors: list[str] = []
    for role in sorted(applications):
        config = _wazuh_config(applications[role]) or {}
        if (
            entity_name(role) == PROVIDER_ENTITY
            or not runs_containers(roles_dir, role)
            or opted_out(config.get("enabled"))
        ):
            continue
        owners.setdefault(entity_name(role), []).append(role)
        if role in RESERVED_TAGS:
            errors.append(
                f"{role}: Wazuh tag '{role}' is reserved for the agent or the ruleset"
            )
        elif JOURNALD_DECODER in role:
            errors.append(
                f"{role}: Wazuh tag '{role}' contains '{JOURNALD_DECODER}', which Wazuh's default decoder claims"
            )
    errors.extend(
        f"{', '.join(roles)}: share the entity '{entity}', so their Wazuh decoders "
        f"'{decoder_name(entity)}' collide"
        for entity, roles in sorted(owners.items())
        if len(roles) > 1
    )
    return errors


def _shared_rules(roles_dir: Path) -> tuple[int, ...]:
    path = str(roles_dir / MANAGER_ROLE / ROLE_FILE_VARS_MAIN)
    manager_vars = load_yaml_any(path, default_if_missing={}) or {}
    rule = manager_vars.get(HTTP_CANARY_RULE_VAR)
    return (rule,) if isinstance(rule, int) else ()


def _block_start(
    role: str, application: dict[str, Any], directory: Path
) -> tuple[list[str], int | None]:
    config = _wazuh_config(application)
    start = config.get("rule_block") if config is not None else None
    if start is None:
        if ruleset_file(directory, "rules").is_file():
            return [
                f"{role}: declares Wazuh rules but sets no services.wazuh.rule_block"
            ], None
        return [], None
    if not _is_int(start):
        return [f"{role}: services.wazuh.rule_block must be an integer"], None
    if start < RULE_BLOCK_MIN or start + RULE_BLOCK_SIZE - 1 > RULE_BLOCK_MAX:
        return [
            f"{role}: rule block {start}-{start + RULE_BLOCK_SIZE - 1} is outside "
            f"{RULE_BLOCK_MIN}-{RULE_BLOCK_MAX}"
        ], start
    return [], start


def _app_errors(
    role: str, start: int, directory: Path, shared_rules: tuple[int, ...]
) -> list[str]:
    file_errors, correlation = _file_errors(role, entity_name(role), start, directory)
    scope = _SampleScope(
        range(start, start + APP_RULE_LIMIT), correlation, (), shared_rules
    )
    return [*file_errors, *_sample_errors(role, directory, scope)]


def rule_block_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """
    Args:
        applications: role id to merged application defaults.
        roles_dir: the directory holding ``<role>/files/wazuh`` and the manager
            role's ``vars/main.yml``, whose ``WAZUH_HTTP_CANARY_RULE_ID`` an app
            sample may name besides its own block, to prove the app's real access
            log fires the HTTP canary.

    Returns:
        One message per violation of a role's Wazuh rule block, rule files or
        samples, empty when everything is consistent.
    """
    errors: list[str] = []
    blocks: list[tuple[int, str]] = []
    shared_rules = _shared_rules(roles_dir)
    provider_scope = _SampleScope(
        range(BASE_RULE_MIN, BASE_RULE_MAX + 1), {}, SAMPLE_PROGRAMS, ()
    )
    for role in sorted(applications):
        directory = wazuh_dir(roles_dir, role)
        if entity_name(role) == PROVIDER_ENTITY:
            errors.extend(_sample_errors(role, directory, provider_scope))
            continue
        start_errors, start = _block_start(role, applications[role], directory)
        errors.extend(start_errors)
        if start is None:
            continue
        blocks.append((start, role))
        errors.extend(_app_errors(role, start, directory, shared_rules))
    blocks.sort()
    errors.extend(
        f"{role} and {next_role}: rule blocks {start} and {next_start} overlap"
        for (start, role), (next_start, next_role) in itertools.pairwise(blocks)
        if next_start < start + RULE_BLOCK_SIZE
    )
    return errors
