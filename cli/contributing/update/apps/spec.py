from __future__ import annotations

import re
from typing import NamedTuple

GH_TIMEOUT_SECONDS = 120


INSTALLATION_TOKEN_SECONDS = 3600


API_URL = "https://api.github.com"


API_VERSION = "2022-11-28"


JWT_BACKDATE_SECONDS = 60


JWT_LIFETIME_SECONDS = 540


EXIT_NOT_YET = 75


MAIN_BRANCH = "main"


UPDATER_ENVIRONMENT = "updater"


MERGE_ENVIRONMENT = "auto-merge"


UPDATER_NAMES = ("BOT_APP_CLIENT_ID", "BOT_APP_PRIVATE_KEY")


TRANSLATE_NAMES = ("TRANSLATE_APP_CLIENT_ID", "TRANSLATE_APP_PRIVATE_KEY")


MERGE_NAMES = ("MERGE_APP_CLIENT_ID", "MERGE_APP_PRIVATE_KEY")


KEYS_DELETED_VARIABLE = "BOT_APP_OLD_KEYS_DELETED_AT"


KEY_HOMES = {"BOT_APP_": UPDATER_ENVIRONMENT, "MERGE_APP_": MERGE_ENVIRONMENT}


UPDATE_PREFIXES = ("update/", "dependabot/")


UPDATE_REFS = frozenset(f"refs/heads/{prefix}**" for prefix in UPDATE_PREFIXES)


UPDATE_RULES = frozenset({"creation", "update", "deletion"})


ADMIN_ROLE_ID = 5


DEPENDABOT_SLUG = "dependabot"


MAIN_RULESET = "Main"


PERMISSION_LABELS = {
    "contents": "'Contents'",
    "pull_requests": "'Pull requests'",
    "workflows": "'Workflows'",
}


CLIENT_ID_PATTERN = re.compile(r"Iv[0-9A-Za-z.]{8,}")


class AppSpec(NamedTuple):
    names: tuple[str, str]
    environment: str | None
    permissions: tuple[str, ...]


APPS = {
    "updater": AppSpec(
        UPDATER_NAMES, UPDATER_ENVIRONMENT, ("contents", "pull_requests")
    ),
    "translate": AppSpec(TRANSLATE_NAMES, None, ("contents", "pull_requests")),
    "merge": AppSpec(
        MERGE_NAMES, MERGE_ENVIRONMENT, ("contents", "pull_requests", "workflows")
    ),
}


class NotYetError(Exception):
    pass


class AppRequestError(Exception):
    pass
