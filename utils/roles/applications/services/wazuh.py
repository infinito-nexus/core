from __future__ import annotations

import itertools
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, Any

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


def wazuh_dir(roles_dir: Path, role: str) -> Path:
    """Return the directory of a role's Wazuh rule, decoder and sample files.

    Args:
        roles_dir: the directory holding every role.
        role: the role id.
    """
    return roles_dir / role / "files" / SERVICE_KEY


def ruleset_file(directory: Path, kind: str) -> Path:
    """Return a role's rule or decoder file.

    Args:
        directory: the role's ``wazuh_dir``.
        kind: one of ``RULESET_KINDS``.
    """
    return directory / f"{kind}.xml"


def _wazuh_config(application: dict[str, Any]) -> dict[str, Any] | None:
    services = application.get("services") or {}
    config = services.get(SERVICE_KEY) if isinstance(services, dict) else None
    return config if isinstance(config, dict) else None


def decoder_name(entity: str) -> str:
    """Return the base parent decoder name of an app.

    Args:
        entity: the role's entity name.
    """
    return f"infinito-{entity}"


def runs_containers(roles_dir: Path, role: str) -> bool:
    """Return whether a role renders a compose file, so its containers log to journald.

    Args:
        roles_dir: the directory holding every role.
        role: the role id, which is also its journald tag.
    """
    return (roles_dir / role / ROLE_FILE_TEMPL_COMPOSE).is_file()


def opted_out(enabled: Any) -> bool:
    """Return whether a ``services.wazuh.enabled`` value switches collection off.

    Args:
        enabled: the value as written or as rendered; absent means collected.
    """
    return enabled is False or (
        isinstance(enabled, str) and enabled.strip().lower() == "false"
    )


def docker_rule_ids(rule_block: int) -> dict[str, int]:
    """Return the central Docker attribution rule IDs of an app block.

    Args:
        rule_block: the app's ``services.wazuh.rule_block``.

    Returns:
        ``{oom, healthcheck, swarm, compose}`` rule IDs at the top of the block.
    """
    return {kind: rule_block + offset for kind, offset in DOCKER_RULE_OFFSETS.items()}


def load_secret_probes(path: Path) -> list[dict[str, Any]]:
    """Return a role's secret probes for check I of the Wazuh CLI test.

    Args:
        path: the role's ``files/wazuh/secret_probes.yml``; absent means none.

    Returns:
        The probes in file order, each ``{secret, path}`` and optionally
        ``data``, ``headers`` and ``referer``.
    """
    return list(load_yaml_any(str(path), default_if_missing=[]) or [])


def load_samples(path: Path) -> list[dict[str, Any]]:
    """Return a role's samples with ``log`` normalised to a list of lines.

    Args:
        path: the role's ``files/wazuh/samples.yml``; absent means no samples.

    Returns:
        ``[{lines, rule, level}]`` in file order, plus ``program`` where the
        sample names one (only the Wazuh role's own-tag samples do).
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


def _is_correlation(rule: ET.Element) -> bool:
    return (
        rule.get("frequency") is not None
        or rule.find("if_matched_sid") is not None
        or rule.find("if_matched_group") is not None
    )


def _file_errors(
    role: str, entity: str, start: int, directory: Path
) -> tuple[list[str], dict[int, bool]]:
    errors: list[str] = []
    correlation: dict[int, bool] = {}
    block = range(start, start + RULE_BLOCK_SIZE)
    rules_path = ruleset_file(directory, "rules")
    if rules_path.is_file():
        try:
            rules = list(_parse(rules_path).iter("rule"))
        except ET.ParseError as exc:
            return [f"{rules_path}: not parseable: {exc}"], correlation
        for rule in rules:
            rule_id = int(rule.get("id", "0"))
            if rule_id in correlation:
                errors.append(f"{role}: rule id {rule_id} is defined twice")
            correlation[rule_id] = _is_correlation(rule)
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
            parents = _ids(rule.findtext("if_sid")) + _ids(
                rule.findtext("if_matched_sid")
            )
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
    decoders_path = ruleset_file(directory, "decoders")
    if decoders_path.is_file():
        try:
            decoders = _parse(decoders_path).iter("decoder")
        except ET.ParseError as exc:
            return [*errors, f"{decoders_path}: not parseable: {exc}"], correlation
        errors.extend(
            f"{role}: decoder '{decoder.get('name')}' needs <parent>{decoder_name(entity)}</parent>"
            for decoder in decoders
            if (decoder.findtext("parent") or "").strip() != decoder_name(entity)
        )
    return errors, correlation


def _single_line(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value.strip() != ""
        and "\n" not in value
        and "\r" not in value
    )


def _sample_errors(
    role: str,
    directory: Path,
    allowed: range,
    correlation: dict[int, bool],
    programs: tuple[str, ...] = (),
    shared_rules: tuple[int, ...] = (),
) -> list[str]:
    path = directory / SAMPLES_FILE
    samples = load_yaml_any(str(path), default_if_missing=[]) or []
    if not isinstance(samples, list):
        return [f"{path}: must be a list of {{log, rule, level}}"]
    errors: list[str] = []
    covered: set[int] = set()
    keys = {"log", "rule", "level"}
    for index, sample in enumerate(samples):
        where = f"{role}: sample {index + 1}"
        if not isinstance(sample, dict) or not (
            set(sample) == keys or (programs and set(sample) == keys | {"program"})
        ):
            errors.append(
                f"{where}: needs exactly the keys log, rule, level"
                + (", and optionally program" if programs else "")
            )
            continue
        if "program" in sample and sample["program"] not in programs:
            errors.append(f"{where}: program must be one of {', '.join(programs)}")
        rule, level, log = sample["rule"], sample["level"], sample["log"]
        if not isinstance(level, int) or isinstance(level, bool):
            errors.append(f"{where}: level must be an integer")
        if (
            not isinstance(rule, int)
            or isinstance(rule, bool)
            or (rule not in allowed and rule not in shared_rules)
        ):
            errors.append(f"{where}: rule {rule} is outside {allowed[0]}-{allowed[-1]}")
            continue
        covered.add(rule)
        if isinstance(log, list):
            if len(log) < 2:
                errors.append(f"{where}: a log list needs at least 2 lines")
            if not correlation.get(rule, False):
                errors.append(
                    f"{where}: a log list is only allowed for a correlation rule "
                    "(frequency, if_matched_sid, if_matched_group)"
                )
            if not all(_single_line(line) for line in log):
                errors.append(
                    f"{where}: every log line must be a single non-empty line"
                )
        elif not _single_line(log):
            errors.append(
                f"{where}: log must be a single non-empty line or a list of them"
            )
    errors.extend(
        f"{role}: rule {rule_id} has no sample"
        for rule_id in sorted(set(correlation) - covered)
    )
    return errors


def _opted_in(application: dict[str, Any]) -> bool:
    config = _wazuh_config(application)
    return (
        config is not None
        and "enabled" in config
        and not opted_out(config.get("enabled"))
    )


def tag_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """Check that every collected role's journald tag is usable and its own.

    A role is collected when it renders a compose file and does not switch
    Wazuh off with ``services.wazuh.enabled: false``. Its journald tag is its
    ``application_id``, and its base decoder is named after its entity.

    Args:
        applications: role id to merged application defaults.
        roles_dir: the directory holding every role.

    Returns:
        One message per collected role whose tag is one of the
        ``RESERVED_TAGS`` or contains the name Wazuh's default ``systemd``
        decoder claims, or whose entity, and so its decoder, it shares with
        another collected role.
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


def opt_out_errors(applications: dict[str, Any]) -> list[str]:
    """Check that every role that switches Wazuh off says why.

    Args:
        applications: role id to merged application defaults, unrendered.

    Returns:
        One message per role whose ``services.wazuh.enabled`` is a literal
        ``false`` without a non-empty ``services.wazuh.reason``.
    """
    errors = []
    for role in sorted(applications):
        config = _wazuh_config(applications[role])
        if config is None or config.get("enabled") is not False:
            continue
        reason = config.get(OPT_OUT_REASON_KEY)
        if not isinstance(reason, str) or not reason.strip():
            errors.append(
                f"{role}: services.wazuh.enabled is false, so its container logs never reach "
                f"Wazuh; add services.wazuh.{OPT_OUT_REASON_KEY} with the reason"
            )
    return errors


def rule_block_errors(applications: dict[str, Any], roles_dir: Path) -> list[str]:
    """Check every role's Wazuh rule block, rule files and samples.

    Args:
        applications: role id to merged application defaults.
        roles_dir: the directory holding ``<role>/files/wazuh`` and the manager
            role's ``vars/main.yml``, whose ``WAZUH_HTTP_CANARY_RULE_ID`` an app
            sample may name besides its own block, to prove the app's real access
            log fires the HTTP canary.

    Returns:
        One message per violation, empty when everything is consistent.
    """
    errors: list[str] = []
    blocks: list[tuple[int, str]] = []
    manager_vars = (
        load_yaml_any(
            str(roles_dir / MANAGER_ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        )
        or {}
    )
    shared_rules = tuple(
        rule
        for rule in (manager_vars.get(HTTP_CANARY_RULE_VAR),)
        if isinstance(rule, int)
    )
    for role in sorted(applications):
        entity = entity_name(role)
        directory = wazuh_dir(roles_dir, role)
        if entity == PROVIDER_ENTITY:
            errors.extend(
                _sample_errors(
                    role,
                    directory,
                    range(BASE_RULE_MIN, BASE_RULE_MAX + 1),
                    {},
                    SAMPLE_PROGRAMS,
                )
            )
            continue
        config = _wazuh_config(applications[role])
        opted_in = _opted_in(applications[role])
        start = config.get("rule_block") if config is not None else None
        if start is None:
            if opted_in or ruleset_file(directory, "rules").is_file():
                errors.append(
                    f"{role}: declares Wazuh rules or opts in, but sets no services.wazuh.rule_block"
                )
            continue
        if not isinstance(start, int) or isinstance(start, bool):
            errors.append(f"{role}: services.wazuh.rule_block must be an integer")
            continue
        if start < RULE_BLOCK_MIN or start + RULE_BLOCK_SIZE - 1 > RULE_BLOCK_MAX:
            errors.append(
                f"{role}: rule block {start}-{start + RULE_BLOCK_SIZE - 1} is outside "
                f"{RULE_BLOCK_MIN}-{RULE_BLOCK_MAX}"
            )
        blocks.append((start, role))
        file_errors, correlation = _file_errors(role, entity, start, directory)
        errors.extend(file_errors)
        errors.extend(
            _sample_errors(
                role,
                directory,
                range(start, start + APP_RULE_LIMIT),
                correlation,
                shared_rules=shared_rules,
            )
        )
    blocks.sort()
    errors.extend(
        f"{role} and {next_role}: rule blocks {start} and {next_start} overlap"
        for (start, role), (next_start, next_role) in itertools.pairwise(blocks)
        if next_start < start + RULE_BLOCK_SIZE
    )
    return errors
