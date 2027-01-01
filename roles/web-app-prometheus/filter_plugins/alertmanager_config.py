from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ansible.module_utils.parsing.convert_bool import boolean

from utils.cache import ROLES_DIR
from utils.roles.applications.wazuh.channels import stays_inside
from utils.roles.applications.wazuh.messages import (
    ALERT,
    DEPLOY,
    EXPECTED,
    TELLS_APART,
    letter,
    sent,
    subject,
)
from utils.roles.applications.wazuh.texts import Texts

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

RUNNING = "DeployRunning"
ALL, FINDINGS, NOBODY = "default", "findings", "nobody"
MATTERMOST = "web-app-mattermost"
SUMMARY = "[{{ .Status | toUpper }}] {{ .CommonAnnotations.summary }}"
DESCRIPTION = "{{ .CommonAnnotations.description }}"


def _mail(receiver: str, title: str, **more: Any) -> dict[str, Any]:
    return {
        "to": receiver,
        "headers": {"Subject": title},
        **more,
    }


def _telegram(given: Mapping[str, Any], **more: Any) -> dict[str, Any]:
    telegram = given["telegram"]
    return {
        "api_url": telegram["api_url"],
        "bot_token": given["telegram_token"],
        "chat_id": int(telegram["chat_id"]),
        **more,
    }


def _global(email: Mapping[str, Any], resolved: str) -> dict[str, Any]:
    if not boolean(email["enabled"]):
        return {"resolve_timeout": resolved}
    made = {
        "smtp_smarthost": f"{email['host']}:{email['port']}",
        "smtp_from": email["from"],
        "smtp_hello": email["domain"],
        "smtp_require_tls": boolean(email["tls"]),
        "resolve_timeout": resolved,
    }
    if boolean(email["auth"]):
        made["smtp_auth_username"] = email["username"]
        made["smtp_auth_password"] = email["password"]
    return made


def alertmanager_config(given: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        given: ``email`` as the lookup of that name returns it, the
            ``administrator``, the deployed apps that are ``channels``,
            ``telegram`` with ``api_url`` and ``chat_id``, the
            ``telegram_token`` and the ``mattermost`` address, both empty
            without one, and the ``messages`` and the ``alerts`` settings of
            the Alertmanager.

    Returns:
        The configuration of the Alertmanager. A way without its settings gets
        no receiver. A message about a finding of Wazuh names the address of a
        visitor only to a mailbox :func:`stays_inside` accepts.
    """
    messages, alerts = given["messages"], given["alerts"]
    texts = Texts(ROLES_DIR)

    def finding(channel: str, *, source: bool) -> tuple[str, str]:
        language = messages["languages"][channel]
        values = sent(language)
        words = texts.words(language)
        return subject(values), letter(words, values, source=source)

    everyone: dict[str, Any] = {"name": ALL}
    findings: dict[str, Any] = {"name": FINDINGS}
    if boolean(given["email"]["enabled"]):
        person = given["administrator"]
        receiver = person.get("secondary_email") or person["email"]
        everyone["email_configs"] = [_mail(receiver, SUMMARY, send_resolved=True)]
        inside = stays_inside(given["email"], receiver)
        title, text = finding("mail", source=inside)
        findings["email_configs"] = [
            _mail(receiver, title, send_resolved=False, html="", text=text)
        ]
    if given["telegram_token"] and int(given["telegram"]["chat_id"]):
        everyone["telegram_configs"] = [
            _telegram(given, send_resolved=True, parse_mode="HTML")
        ]
        title, text = finding("telegram", source=False)
        findings["telegram_configs"] = [
            _telegram(
                given, send_resolved=False, parse_mode="", message=f"{title}\n\n{text}"
            )
        ]
    if given["mattermost"] and MATTERMOST in given["channels"]:
        everyone["slack_configs"] = [
            {
                "api_url": given["mattermost"],
                "send_resolved": True,
                "title": SUMMARY,
                "text": DESCRIPTION,
            }
        ]
    return {
        "global": _global(given["email"], alerts["resolved"]),
        "route": {
            "group_by": ["alertname", "app"],
            "group_wait": alerts["wait"],
            "group_interval": alerts["interval"],
            "repeat_interval": alerts["repeat"],
            "receiver": ALL,
            "routes": [
                {"matchers": [f'alertname = "{RUNNING}"'], "receiver": NOBODY},
                {
                    "matchers": [f'alertname = "{ALERT}"'],
                    "receiver": FINDINGS,
                    "group_by": ["alertname", *TELLS_APART],
                    "group_wait": messages["wait"],
                },
                {
                    "matchers": ['severity = "critical"'],
                    "repeat_interval": alerts["repeat_critical"],
                },
            ],
        },
        "receivers": [everyone, findings, {"name": NOBODY}],
        "inhibit_rules": [
            {
                "source_matchers": ['severity = "critical"'],
                "target_matchers": ['severity = "warning"'],
                "equal": ["alertname", "app"],
            },
            {
                "source_matchers": [f'alertname = "{RUNNING}"'],
                "target_matchers": [f'{DEPLOY} = "{EXPECTED}"'],
            },
        ],
    }


class FilterModule:
    def filters(self) -> dict[str, Callable[..., Any]]:
        return {"alertmanager_config": alertmanager_config}
