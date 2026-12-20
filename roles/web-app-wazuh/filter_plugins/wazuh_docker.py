import json
import re

from utils.cache.yaml import load_yaml_str

COMPOSE_LABEL = "com.docker.compose.project"
STACK_LABEL = "com.docker.stack.namespace"
EXEC_DIE = "exec_die"
SHELL_PREFIX = "/bin/sh -c "


def wazuh_healthcheck_actions(compose_text):
    """
    Args:
        compose_text: the rendered ``compose.yml`` of an app.

    Returns:
        Sorted unique commands as they appear after ``exec_create: `` and
        ``exec_start: `` in a Docker event: ``CMD`` arguments joined by spaces,
        ``CMD-SHELL`` and a plain string run through ``/bin/sh -c``, ``$$``
        reduced to the ``$`` Docker receives. Disabled checks are left out.
    """
    services = (load_yaml_str(compose_text) or {}).get("services") or {}
    commands = (_healthcheck_command(service) for service in services.values())
    return sorted(
        {command.replace("$$", "$") for command in commands if command is not None}
    )


def _healthcheck_command(service):
    healthcheck = (service or {}).get("healthcheck") or {}
    test = healthcheck.get("test")
    if healthcheck.get("disable") or not test:
        return None
    if isinstance(test, str):
        return SHELL_PREFIX + test
    if test[0] == "CMD":
        return " ".join(test[1:])
    if test[0] == "CMD-SHELL":
        return SHELL_PREFIX + " ".join(test[1:])
    return None


def _xml_text(value):
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def wazuh_healthcheck_pattern(actions):
    """
    Args:
        actions: the app's health-check commands from ``wazuh_healthcheck_actions``.

    Returns:
        A PCRE2 pattern, escaped for XML text, that matches ``exec_die`` and ``exec_create`` or
        ``exec_start`` with exactly one of the commands, nothing else.
    """
    if not actions:
        return f"^{EXEC_DIE}$"
    commands = "|".join(re.escape(action) for action in actions)
    return _xml_text(f"^(?:{EXEC_DIE}|exec_(?:create|start): (?:{commands}))$")


def _event(action, label, project, name):
    return json.dumps(
        {
            "integration": "docker",
            "docker": {
                "Type": "container",
                "Action": action,
                "Actor": {
                    "ID": "0" * 64,
                    "Attributes": {label: project, "image": "probe:1", "name": name},
                },
                "scope": "local",
                "time": 1792739236,
                "timeNano": 1792739236000000000,
            },
        }
    )


def _app_events(entity, ids, commands, levels):
    events = [
        (action, COMPOSE_LABEL, entity, ids["compose"], levels["app"])
        for action in ("start", "die", "exec_start: sh")
    ]
    events += [
        ("oom", COMPOSE_LABEL, entity, ids["oom"], levels["oom"]),
        ("oom", STACK_LABEL, entity, ids["oom"], levels["oom"]),
        (EXEC_DIE, COMPOSE_LABEL, entity, ids["healthcheck"], 0),
        ("start", STACK_LABEL, entity, ids["swarm"], levels["app"]),
    ]
    if commands:
        events += [
            (
                f"exec_start: {commands[0]}",
                COMPOSE_LABEL,
                entity,
                ids["healthcheck"],
                0,
            ),
            (
                f"exec_start: {commands[0]}; id",
                COMPOSE_LABEL,
                entity,
                ids["compose"],
                levels["app"],
            ),
        ]
    events.append(
        (
            "start",
            COMPOSE_LABEL,
            f"not-{entity}",
            levels["foreign_rule"],
            levels["foreign_level"],
        )
    )
    return events


def wazuh_docker_samples(entities, healthchecks, levels):
    """
    Args:
        entities: ``WAZUH_RULESET_ENTITIES``, each with ``entity``, ``role`` and ``docker`` rule IDs.
        healthchecks: ``{entity: [command]}`` from ``wazuh_healthcheck_actions``;
            an app without an entry has no known health checks yet.
        levels: ``app`` (level of the compose and swarm attribution rules),
            ``oom`` (level of the OOM rule), ``foreign_rule`` (the default Docker
            rule a start event of another project hits) and ``foreign_level``
            (that rule's level).

    Returns:
        ``[{role, line, rule, level}]``: start, die, a real exec and exec_die
        for the compose label, an OOM kill for each label, a start for the swarm label, the first
        health-check command (when the app has one), the same command with a
        suffix, and a start of a foreign project that must not be attributed.
    """
    samples = []
    for app in entities:
        entity = app["entity"]
        for action, label, project, rule, level in _app_events(
            entity, app["docker"], healthchecks.get(entity), levels
        ):
            samples.append(
                {
                    "role": app["role"],
                    "line": _event(action, label, project, entity),
                    "rule": rule,
                    "level": level,
                }
            )
    return samples


class FilterModule:
    def filters(self):
        return {
            "wazuh_healthcheck_actions": wazuh_healthcheck_actions,
            "wazuh_healthcheck_pattern": wazuh_healthcheck_pattern,
            "wazuh_docker_samples": wazuh_docker_samples,
        }
