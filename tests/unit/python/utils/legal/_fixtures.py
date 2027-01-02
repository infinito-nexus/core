from __future__ import annotations

import copy
from typing import Any

VOCABULARY: dict[str, Any] = {
    "purposes": frozenset(
        {"account", "content", "statistics", "operation", "consent", "ai"}
    ),
    "data": frozenset({"identity", "contact", "content", "usage", "technical"}),
    "bases": frozenset({"consent", "contract", "legitimate_interests"}),
    "retention": frozenset(
        {"session", "months_13", "account", "operator", "years_1", "deletion"}
    ),
    "storage_kinds": frozenset(
        {"cookie", "local_storage", "session_storage", "indexed_db", "cache"}
    ),
    "parties": frozenset({"instance", "external"}),
    "ai_models": frozenset({"none", "instance", "provider"}),
    "routes": frozenset({"setting", "redirect", "selector", "script", "none"}),
    "statistics_levels": frozenset({"none", "anonymous", "full"}),
    "safeguards": frozenset({"adequacy", "standard_clauses"}),
    "eea": frozenset({"DE", "FR", "NO"}),
    "cookie_categories": {"essential": False, "statistics": True},
}

_GITEA: dict[str, Any] = {
    "processing": [
        {
            "purpose": "account",
            "data": ["identity", "contact"],
            "basis": "contract",
            "retention": "account",
            "recipients": [],
            "evidence": "https://docs.gitea.com/administration/config-cheat-sheet",
        },
        {
            "purpose": "content",
            "data": ["content"],
            "basis": "contract",
            "retention": "account",
            "recipients": [
                {
                    "name": "Mirror host",
                    "country": "US",
                    "safeguard": "standard_clauses",
                }
            ],
            "evidence": "services.gitea.mirror",
        },
    ],
    "storage": [
        {
            "name": "i_like_gitea",
            "kind": "cookie",
            "purpose": "account",
            "category": "essential",
            "lifetime": "session",
            "party": "instance",
            "evidence": "https://docs.gitea.com/administration/config-cheat-sheet",
        }
    ],
    "external_hosts": [
        {
            "host": "secure.gravatar.com",
            "purpose": "content",
            "country": "US",
            "safeguard": "adequacy",
            "evidence": "services.gitea.gravatar",
        }
    ],
    "ai": {"interaction": False, "synthetic": False, "models": "none"},
    "publishes_user_content": True,
    "native_entry": {"route": "selector", "selector": "footer .right-links"},
}

_SILENT: dict[str, Any] = {
    "processing": [],
    "storage": [],
    "external_hosts": [],
    "ai": {"interaction": False, "synthetic": False, "models": "none"},
    "publishes_user_content": False,
}


_KEYCLOAK: dict[str, Any] = {
    **_SILENT,
    "processing": [
        {
            "purpose": "account",
            "data": ["identity"],
            "basis": "contract",
            "retention": "account",
            "recipients": [],
            "evidence": "https://www.keycloak.org/docs",
        }
    ],
    "storage": [
        {
            "name": "KEYCLOAK_SESSION",
            "kind": "cookie",
            "purpose": "account",
            "category": "essential",
            "lifetime": "session",
            "party": "instance",
            "evidence": "https://www.keycloak.org/docs",
        }
    ],
    "native_entry": {"route": "setting"},
}

_CHAT: dict[str, Any] = {
    **_SILENT,
    "ai": {"interaction": True, "synthetic": True, "models": "instance"},
    "native_entry": {"route": "script", "reason": "single page app without footer"},
}

INSTANCE: dict[str, Any] = {
    "company": {
        "titel": "Example Ltd",
        "address": {
            "street": "Main Street 1",
            "postal_code": "12345",
            "city": "Town",
            "country": "Germany",
        },
    },
    "contact": {"email": "contact@example.org", "phone": ""},
    "legal": {
        "editorial_responsible": "Jane Doe",
        "source_code": "https://example.org/code",
        "representative": "",
        "register": "",
        "vat_id": "DE123456789",
        "supervisory_authority": "",
        "professional_rules": "",
        "dispute_resolution": "unwilling",
        "dispute_board": "",
        "dsa_contact": "dsa@example.org",
        "officer": {"name": "", "email": "", "address": ""},
        "authority": {"name": "", "address": "", "url": ""},
        "processors": [{"name": "Host GmbH", "purpose": "operation", "country": "DE"}],
        "statements": {"accessibility": "", "terms": ""},
    },
}


def applications() -> dict[str, Any]:
    """
    Returns:
        A fresh ``applications`` tree: gitea using the shared keycloak, an
        AI chat, and an undeployed role.
    """
    return copy.deepcopy(
        {
            "web-app-gitea": {
                "legal": _GITEA,
                "license": {"spdx": "MIT", "url": "https://gitea.com/license"},
                "services": {"sso": {"enabled": True, "shared": True}},
            },
            "web-app-keycloak": {
                "legal": _KEYCLOAK,
                "license": {
                    "spdx": "Apache-2.0",
                    "url": "https://keycloak.org/license",
                },
                "services": {
                    "keycloak": {"enabled": True, "shared": True, "provides": "sso"}
                },
            },
            "web-app-chat": {"legal": _CHAT, "services": {}},
            "web-app-idle": {"legal": _SILENT, "services": {}},
        }
    )


DOMAINS = {
    "web-app-gitea": "git.example.org",
    "web-app-keycloak": ["auth.example.org"],
    "web-app-chat": "chat.example.org",
}


def gitea() -> dict[str, Any]:
    """
    Returns:
        A fresh valid declaration of a web role with SSO, user content and a
        transfer outside the EEA.
    """
    return copy.deepcopy(_GITEA)


def silent() -> dict[str, Any]:
    """
    Returns:
        A fresh valid declaration of a role without a web face that processes
        no personal data.
    """
    return copy.deepcopy(_SILENT)
