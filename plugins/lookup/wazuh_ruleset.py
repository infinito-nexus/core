from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase

from utils.cache import ROLES_DIR
from utils.roles.applications.services.wazuh import (
    AGENT_COLLECT_ALL_KEY,
    AGENT_ROLE,
    CANARY_KEY,
    CONTAINER_COMM,
    DEPLOY_TAG,
    DEPLOYED_CODE_RULE_IDS,
    DEPLOYED_CODE_TAG,
    FIM_TAG,
    GIT_SETTINGS_RULE_IDS,
    GIT_SETTINGS_TAG,
    JOURNALD_DECODER,
    JOURNALD_PROGRAM,
    OWN_TAGS,
    PROBES_FILE,
    PROVIDER_ENTITY,
    RULESET_KINDS,
    SAMPLES_FILE,
    SELFTEST_TAG,
    SERVICE_KEY,
    SYSTEM_TAGS,
    WATCH_TAG,
    decoder_name,
    docker_rule_ids,
    load_samples,
    load_secret_probes,
    opted_out,
    ruleset_file,
    runs_containers,
    wazuh_dir,
)
from utils.roles.applications.services.wazuh.canary import http_canary
from utils.roles.applications.services.wazuh.log_files import (
    HOST_LOG_FILES_KEY,
    log_file_sources,
)
from utils.roles.entity.name import entity_name

if TYPE_CHECKING:
    from collections.abc import Callable

    Reader = Callable[[str, str, Any], Any]


def _scope_roles(
    vars_: dict[str, Any], scope: Any, applications: dict[str, Any]
) -> list[str]:
    if scope == "deployment":
        in_scope = [name for name, hosts in vars_["groups"].items() if hosts]
    elif scope == "host":
        in_scope = list(vars_["group_names"])
    else:
        raise AnsibleError(
            f"wazuh_ruleset: scope must be 'host' or 'deployment', got {scope!r}."
        )
    return sorted(name for name in in_scope if name in applications)


def _role_source(
    role: str, read: Reader, collect_all: bool
) -> tuple[dict[str, str], bool] | None:
    entity = entity_name(role)
    if entity == PROVIDER_ENTITY:
        return None
    if opted_out(read(role, "enabled", None)):
        return None
    opted_in = read(role, "rule_block", None) is not None
    if not (opted_in or (collect_all and runs_containers(ROLES_DIR, role))):
        return None
    source = {
        "entity": entity,
        "role": role,
        "program": role,
        "decoder": decoder_name(entity),
    }
    return source, opted_in


def _log_files(role: str, read: Reader) -> list[dict[str, Any]]:
    host_files = read(role, HOST_LOG_FILES_KEY, []) or []
    if any(not str(path).startswith("/") for path in host_files):
        raise AnsibleError(
            f"wazuh_ruleset: role '{role}' lists a services.{SERVICE_KEY}."
            f"{HOST_LOG_FILES_KEY} entry that is not an absolute host path."
        )
    return log_file_sources(ROLES_DIR, role) + [
        {"path": str(path), "rotate": False} for path in host_files
    ]


def _entity(
    role: str, source: dict[str, str], read: Reader, application: dict[str, Any]
) -> dict[str, Any]:
    rule_block = int(read(role, "rule_block", None))
    return {
        **source,
        "rule_block": rule_block,
        "docker": docker_rule_ids(rule_block),
        "canary": http_canary(
            read(role, CANARY_KEY, None), application, source["entity"]
        ),
        "secret_probes": load_secret_probes(wazuh_dir(ROLES_DIR, role) / PROBES_FILE),
    }


def _ruleset_files(role: str, entity: str) -> list[dict[str, str]]:
    return [
        {"src": str(src), "kind": kind, "name": f"{entity}_{kind}.xml"}
        for kind in RULESET_KINDS
        if (src := ruleset_file(wazuh_dir(ROLES_DIR, role), kind)).is_file()
    ]


def _samples(
    sources: list[tuple[str, dict[str, Any]]], by_program: dict[str, dict[str, str]]
) -> list[dict[str, Any]]:
    samples = []
    for role, source in sources:
        for sample in load_samples(wazuh_dir(ROLES_DIR, role) / SAMPLES_FILE):
            program = sample.pop("program", None)
            tagged = by_program[program] if program else source
            samples.append(
                {
                    "role": role,
                    "program": tagged["program"],
                    "decoder": tagged["decoder"],
                    **sample,
                }
            )
    return samples


def _ruleset(
    applications: dict[str, Any],
    owners: dict[str, str],
    collected: list[dict[str, Any]],
    entities: list[dict[str, Any]],
    files: list[dict[str, str]],
) -> dict[str, Any]:
    own = {tag: {"program": tag, "decoder": tag} for tag in OWN_TAGS}
    journald = {"program": JOURNALD_PROGRAM, "decoder": JOURNALD_DECODER}
    sources = [
        (role, own[SELFTEST_TAG])
        for role in sorted(applications)
        if entity_name(role) == PROVIDER_ENTITY
    ] + [(owners[e["entity"]], e) for e in entities]
    return {
        "selftest": own[SELFTEST_TAG],
        "deploy": own[DEPLOY_TAG],
        "fim": own[FIM_TAG],
        "watch": own[WATCH_TAG],
        "git_settings": own[GIT_SETTINGS_TAG],
        "deployed_code": own[DEPLOYED_CODE_TAG],
        "rule_ids": {
            "git_settings": dict(GIT_SETTINGS_RULE_IDS),
            "deployed_code": dict(DEPLOYED_CODE_RULE_IDS),
        },
        "own": [own[tag] for tag in OWN_TAGS],
        "journald": journald,
        "system_tags": list(SYSTEM_TAGS),
        "container_comm": CONTAINER_COMM,
        "collected": sorted(collected, key=lambda e: e["entity"]),
        "entities": entities,
        "files": sorted(files, key=lambda f: (f["kind"], f["name"])),
        "samples": _samples(sources, {**own, JOURNALD_PROGRAM: journald}),
    }


class LookupModule(LookupBase):
    """
    Args:
        scope: ``deployment`` covers every role with hosts in ``groups``, which
            is what the manager loads rules for; ``host`` covers the roles in
            this host's ``group_names``, which is what its agent collects.

    Returns:
        The Wazuh ruleset of the inventory's roles: ``{selftest, deploy, fim,
        watch, git_settings, deployed_code, rule_ids, own, journald,
        system_tags, container_comm, collected, entities, files, samples}``.
        Every role that renders a compose file is collected: its containers
        log to journald with its ``application_id`` as tag
        (``plugins/lookup/container_logging.py``). A role leaves collection
        only with ``services.wazuh.enabled: false``; the agent role's
        ``services.svc-wazuh-agent.collection.all_apps`` caps collection to
        the roles with rules. A role ships rules by opting in with a
        ``services.wazuh.rule_block``. The
        Wazuh role itself is skipped, because its ``wazuh`` entry is the
        provider, not an opt-in.
        ``rule_ids`` is ``{git_settings, deployed_code}``, each mapping a
        check's event kind (``run``, a finding kind, ``failed``) to the Wazuh
        rule ID it raises, so the rules and the role tests share one source.
        ``system_tags`` lists the host programs the agent collects as root,
        ``container_comm`` the ``_COMM`` of container log lines.
        ``selftest``, ``deploy``, ``fim``, ``watch``, ``git_settings`` and
        ``deployed_code`` are ``{program, decoder}`` of the reserved tags for
        the self-test, the deploy markers, the FIM who-data state, the log
        collector freeze, the GitHub settings check and the deployed code
        check; ``own`` lists the six in that order. ``journald``
        is ``{program, decoder}`` of journald's own messages, which report
        rate-limit suppression. ``collected`` is
        ``[{entity, role, program, decoder, files}]`` sorted by ``entity``, one
        per collected role: ``program`` is the journald tag, the role id,
        ``decoder`` its base parent decoder, and ``files`` the log files it
        declares, ``{volume, pattern, rotate}`` on its volumes and ``{path,
        rotate}`` for its ``services.wazuh.host_log_files``. ``entities`` is
        ``[{entity, role, program, decoder, rule_block, docker, canary,
        secret_probes}]`` sorted by ``entity``, the collected roles that opt
        in with a rule block: ``docker`` holds the
        ``{oom, healthcheck, swarm, compose}`` IDs of its central Docker
        attribution rules, ``canary`` whether the HTTP canary covers it, which
        it does when it publishes ``services.<entity>.ports.local.http`` and
        does not set ``services.wazuh.canary: false``, and
        ``secret_probes`` the requests of its ``files/wazuh/secret_probes.yml``
        that check I of the Wazuh CLI test sends.
        ``files`` is ``[{src, kind, name}]`` sorted by ``kind`` and ``name``:
        ``src`` is ``roles/<role>/files/wazuh/<kind>.xml``, ``kind`` is
        ``decoders`` or ``rules``, and ``name`` is ``<entity>_<kind>.xml``.
        A role without one or both files contributes only the files it has.
        ``samples`` is ``[{role, program, decoder, lines, rule, level}]``:
        the Wazuh role's samples first (self-test unless the sample names
        another own tag or ``systemd-journald`` in ``program``), then each opted-in role's
        ``files/wazuh/samples.yml`` in entity order.

    Raises:
        AnsibleError: two collected roles share an entity name, so their
            decoders would collide, or a ``host_log_files`` entry is not an
            absolute path.
    """

    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        templar = getattr(self, "_templar", None)
        applications = lookup_loader.get(
            "applications", loader=self._loader, templar=templar
        ).run([], variables=vars_)[0]
        config = lookup_loader.get("config", loader=self._loader, templar=templar)

        def read(role: str, key: str, absent: Any) -> Any:
            return config.run(
                [role, f"services.{SERVICE_KEY}.{key}", absent], variables=vars_
            )[0]

        collect_all = bool(
            config.run([AGENT_ROLE, AGENT_COLLECT_ALL_KEY], variables=vars_)[0]
        )
        owners: dict[str, str] = {}
        collected: list[dict[str, Any]] = []
        entities: list[dict[str, Any]] = []
        files: list[dict[str, str]] = []
        for role in _scope_roles(vars_, kwargs.get("scope"), applications):
            found = _role_source(role, read, collect_all)
            if found is None:
                continue
            source, opted_in = found
            entity = source["entity"]
            if entity in owners:
                raise AnsibleError(
                    f"wazuh_ruleset: roles '{owners[entity]}' and '{role}' share "
                    f"the entity name '{entity}', so their Wazuh decoders collide."
                )
            owners[entity] = role
            collected.append({**source, "files": _log_files(role, read)})
            if opted_in:
                entities.append(_entity(role, source, read, applications[role]))
                files.extend(_ruleset_files(role, entity))
        entities.sort(key=lambda e: e["entity"])
        return [_ruleset(applications, owners, collected, entities, files)]
