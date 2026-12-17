from __future__ import annotations

import json
import re
import shlex

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from .. import (
    PROJECT_ROOT,  # noqa: TID252  the hyphenated role dir admits no absolute import
)

ROLE = PROJECT_ROOT / "roles/web-app-wordpress"
ADDON_TASKS_ENTRY = ROLE / "tasks/addons/daggerhart-openid-connect-generic.yml"
ADDON_TASKS = ROLE / "tasks/addons/daggerhart-openid-connect-generic-stack-host.yml"
ROLE_VARS = ROLE / ROLE_FILE_VARS_MAIN
REALM = PROJECT_ROOT / "roles/web-app-keycloak/templates/import/realm.json.j2"
OIDC_VARS = PROJECT_ROOT / "group_vars/all/11_oidc.yml"
EMAIL_CLAIM = re.compile(
    r'"user\.attribute":\s*"(?:email|\{\{[^"]* else \'email\' \}\}|\{\{ OIDC\.EMAIL\.CLAIM_SOURCE \}\})",'
    r'[^{}]*?"claim\.name":\s*"(?P<claim>[^"]+)"'
)
SUBJECT_META_KEY = "openid-connect-generic-subject-identity"
PREFIXED = "wp_" + SUBJECT_META_KEY
SITE_PREFIXED = "wp_2_" + SUBJECT_META_KEY
ADMIN = "platformadmin"
KEYCLOAK_ID = "00000000-0000-4000-8000-000000000001"
OTHER_ID = "0d9e8f7a-6b5c-4d3e-2f1a-0b9c8d7e6f5a"
MALLORY = {"ID": 7, "user_login": "mallory"}
DUPLICATE = {"ID": 9, "user_login": ADMIN + "2"}
OTHER_HOLDERS = [MALLORY, DUPLICATE]
WORDPRESS = {
    "WORDPRESS_USER": "www-data",
    "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
    "WORDPRESS_ADMIN_USER": ADMIN,
    "WORDPRESS_DOCKER_HTML_PATH": "/var/www/html",
}
LOCAL_ORIGIN = "https://auth.example.test"
LOCAL_ISSUER = LOCAL_ORIGIN + "/realms/infinito"
EXTERNAL_ISSUER = "https://sso.example.org/realms/infinito"
TOKEN_PATH = "/protocol/openid-connect/token"

ADMIN_KEYS = "{{ WORDPRESS_ADMIN_USER | quote }} --fields=meta_key --format"
ADMIN_IDENTITY_KEYS = "wordpress_oidc_admin_identity_keys"
ADMIN_IDENTITY_READ = "--keys={{ " + ADMIN_IDENTITY_KEYS + " | join(',') | quote }}"
SUBJECT_TASKS = "roles/web-app-keycloak/tasks/utils/subject.yml"
SETTINGS_CLEAR = "wp eval-file"
STORE = "wp user meta update"
HOLDERS = "--fields=ID,user_login"
STRAY_KEYS = "{{ item.ID | quote }} --fields=meta_key --format"
STRAY_IDENTITIES = "item.item.ID"
UNBIND = "wp user meta delete"
OWNERS = "--fields=user_login --format"

filter_loader.add_directory(str(ROLE / "filter_plugins"))
filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))


def _render(expression: str, **variables):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(expression))


def _tasks() -> list[dict]:
    return load_yaml_any(str(ADDON_TASKS), default_if_missing=[])


def _task_running(fragment: str) -> dict:
    matches = [
        t for t in _tasks() if fragment in str(t.get("ansible.builtin.shell", ""))
    ]
    assert len(matches) == 1, f"{ADDON_TASKS} must run '{fragment}' in exactly one task"
    return matches[0]


def _argv(task: dict, **variables) -> list[str]:
    return shlex.split(_render(task["ansible.builtin.shell"], **variables))


def _holds(condition: str, **variables) -> bool:
    return _render("{{ " + condition + " }}", **variables)


def _fact_setting(name: str) -> dict:
    matches = [
        t["ansible.builtin.set_fact"]
        for t in _tasks()
        if name in t.get("ansible.builtin.set_fact", {})
    ]
    assert len(matches) == 1, f"{ADDON_TASKS} must set {name} in one set_fact"
    return matches[0]


def _index(task: dict) -> int:
    return _tasks().index(task)


def _subject_include() -> dict:
    matches = [
        t
        for t in _tasks()
        if SUBJECT_TASKS in str(t.get("ansible.builtin.include_tasks", ""))
    ]
    assert len(matches) == 1, f"{ADDON_TASKS} must include {SUBJECT_TASKS} once"
    return matches[0]


def _admin_subject() -> dict:
    return {"keycloak_subject": KEYCLOAK_ID}


def _identity_keys(admin_keys: list[str]) -> list[str]:
    listing = _task_running(ADMIN_KEYS)
    listed = {
        listing["register"]: {
            "stdout": json.dumps([{"meta_key": k} for k in admin_keys])
        }
    }
    return _render(_fact_setting(ADMIN_IDENTITY_KEYS)[ADMIN_IDENTITY_KEYS], **listed)


def _identity_reads() -> tuple[dict, dict]:
    reads = [
        t
        for t in _tasks()
        if ADMIN_IDENTITY_READ in str(t.get("ansible.builtin.shell"))
    ]
    store = _index(_task_running(STORE))
    before = [t for t in reads if _index(t) < store]
    after = [t for t in reads if _index(t) > store]
    assert (len(before), len(after)) == (1, 1), (
        f"{ADDON_TASKS} must read the administrator's identities once before "
        "and once after the bind"
    )
    return before[0], after[0]


def _asserts() -> list[dict]:
    return [t for t in _tasks() if "ansible.builtin.assert" in t]


def _issuer_assert() -> dict:
    found = [
        t for t in _asserts() if "wordpress_oidc_local_issuer" in t.get("vars", {})
    ]
    assert len(found) == 1, "one assert must pin the issuer"
    return found[0]


def _foreign_identity_guard() -> dict:
    prior, _ = _identity_reads()
    found = [t for t in _asserts() if prior["register"] in str(t.get("vars", {}))]
    assert len(found) == 1, "one assert must check the identities read before the bind"
    return found[0]


def _email_claim_keycloak_emits() -> str:
    match = EMAIL_CLAIM.search(read_text(str(REALM)))
    assert match, f"{REALM} must map the email user attribute to a claim"
    return match.group("claim")


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _keycloak_origin(app: str, key: str) -> str:
    assert (app, key) == ("web-app-keycloak", "url.origin"), (app, key)
    return LOCAL_ORIGIN
