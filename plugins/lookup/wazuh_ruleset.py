from __future__ import annotations

from typing import Any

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
from utils.roles.applications.services.wazuh.log_files import (
    HOST_LOG_FILES_KEY,
    log_file_sources,
)
from utils.roles.entity.name import entity_name


class LookupModule(LookupBase):
    """Return the Wazuh ruleset of the inventory's roles.

    Every role that renders a compose file is collected: its containers log
    to journald with its ``application_id`` as tag
    (``plugins/lookup/container_logging.py``). A role leaves collection only
    with ``services.wazuh.enabled: false``; the operator caps collection to
    the roles with rules through ``services.svc-wazuh-agent.collection.all_apps``.
    A role ships rules by opting in with ``services.wazuh.enabled`` and a
    ``services.wazuh.rule_block``. The Wazuh role itself is skipped, because
    its ``wazuh`` entry is the provider, not an opt-in.

    Args:
        scope: ``deployment`` covers every role with hosts in ``groups``, which
            is what the manager loads rules for; ``host`` covers the roles in
            this host's ``group_names``, which is what its agent collects.

    Returns:
        ``{selftest, deploy, fim, watch, git_settings, deployed_code,
        rule_ids, own, journald, system_tags, container_comm, entities, files,
        samples}``.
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
        ``decoder`` its base parent decoder, and ``files`` the ``{volume,
        pattern}`` log files it declares on its volumes. ``entities`` is
        ``[{entity, role, program, decoder, rule_block, docker, canary}]``, the
        collected roles that opt in with a rule block: ``docker`` holds the
        ``{oom, healthcheck, swarm, compose}`` IDs of its central Docker
        attribution rules, ``canary`` whether it declares
        ``services.wazuh.canary``, an access log the HTTP canary can reach, and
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
        AnsibleError: two opted-in roles share an entity name, so their
            files would overwrite each other, or an opted-in role sets no
            ``services.wazuh.rule_block``.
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

        scope = kwargs.get("scope")
        if scope == "deployment":
            groups = vars_.get("groups") or {}
            in_scope = [name for name, hosts in groups.items() if hosts]
        elif scope == "host":
            in_scope = list(vars_.get("group_names") or [])
        else:
            raise AnsibleError(
                f"wazuh_ruleset: scope must be 'host' or 'deployment', got {scope!r}."
            )
        inventory_roles = sorted(name for name in in_scope if name in applications)

        collect_all = bool(
            config.run([AGENT_ROLE, AGENT_COLLECT_ALL_KEY, True], variables=vars_)[0]
        )
        owners: dict[str, str] = {}
        collected: list[dict[str, Any]] = []
        entities: list[dict[str, Any]] = []
        files: list[dict[str, str]] = []
        for role in inventory_roles:
            entity = entity_name(role)
            if entity == PROVIDER_ENTITY:
                continue
            enabled = config.run(
                [role, f"services.{SERVICE_KEY}.enabled", None], variables=vars_
            )[0]
            if opted_out(enabled):
                continue
            rule_block = config.run(
                [role, f"services.{SERVICE_KEY}.rule_block", None], variables=vars_
            )[0]
            opted_in = enabled is not None and bool(enabled)
            if not (opted_in or (collect_all and runs_containers(ROLES_DIR, role))):
                continue
            if entity in owners:
                raise AnsibleError(
                    f"wazuh_ruleset: roles '{owners[entity]}' and '{role}' share "
                    f"the entity name '{entity}', so their Wazuh decoders collide."
                )
            owners[entity] = role
            source = {
                "entity": entity,
                "role": role,
                "program": role,
                "decoder": decoder_name(entity),
            }
            host_files = config.run(
                [role, f"services.{SERVICE_KEY}.{HOST_LOG_FILES_KEY}", []], variables=vars_
            )[0] or []
            if any(not str(path).startswith("/") for path in host_files):
                raise AnsibleError(
                    f"wazuh_ruleset: role '{role}' lists a services.{SERVICE_KEY}."
                    f"{HOST_LOG_FILES_KEY} entry that is not an absolute host path."
                )
            collected.append(
                {
                    **source,
                    "files": log_file_sources(ROLES_DIR, role)
                    + [{"path": str(path), "rotate": False} for path in host_files],
                }
            )
            if not opted_in:
                continue
            if rule_block is None:
                raise AnsibleError(
                    f"wazuh_ruleset: role '{role}' opts in to Wazuh but sets no "
                    "services.wazuh.rule_block."
                )
            canary = config.run(
                [role, f"services.{SERVICE_KEY}.{CANARY_KEY}", False], variables=vars_
            )[0]
            entities.append(
                {
                    **source,
                    "rule_block": int(rule_block),
                    "docker": docker_rule_ids(int(rule_block)),
                    "canary": bool(canary),
                    "secret_probes": load_secret_probes(
                        wazuh_dir(ROLES_DIR, role) / PROBES_FILE
                    ),
                }
            )
            for kind in RULESET_KINDS:
                src = ruleset_file(wazuh_dir(ROLES_DIR, role), kind)
                if src.is_file():
                    files.append(
                        {"src": str(src), "kind": kind, "name": f"{entity}_{kind}.xml"}
                    )

        collected.sort(key=lambda e: e["entity"])
        entities.sort(key=lambda e: e["entity"])
        files.sort(key=lambda f: (f["kind"], f["name"]))
        own = {tag: {"program": tag, "decoder": tag} for tag in OWN_TAGS}
        journald = {"program": JOURNALD_PROGRAM, "decoder": JOURNALD_DECODER}
        sample_sources = {**own, JOURNALD_PROGRAM: journald}
        sources = [
            (role, own[SELFTEST_TAG])
            for role in sorted(applications)
            if entity_name(role) == PROVIDER_ENTITY
        ] + [(owners[e["entity"]], e) for e in entities]
        samples = []
        for role, source in sources:
            for sample in load_samples(wazuh_dir(ROLES_DIR, role) / SAMPLES_FILE):
                program = sample.pop("program", None)
                tagged = sample_sources[program] if program else source
                samples.append(
                    {
                        "role": role,
                        "program": tagged["program"],
                        "decoder": tagged["decoder"],
                        **sample,
                    }
                )
        return [
            {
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
                "collected": collected,
                "entities": entities,
                "files": files,
                "samples": samples,
            }
        ]
