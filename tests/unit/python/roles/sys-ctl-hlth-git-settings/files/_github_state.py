import base64
import tempfile
from pathlib import Path

from tests.utils import PROJECT_ROOT
from tests.utils.git_forge import git_core, git_github, load_script
from utils.cache.yaml import load_yaml_any

script = load_script(
    "git_settings_check",
    PROJECT_ROOT / "roles/sys-ctl-hlth-git-settings/files/python/script.py",
)

SCOPE = "o/r"
EXPECTED = {
    "organization": "o",
    "owners": ["alice"],
    "repositories": {
        "r": {
            "branch_protection": {
                "required_signatures": True,
                "required_approving_review_count": 2,
                "require_code_owner_review": True,
                "dismiss_stale_reviews": True,
                "force_push_blocked": True,
                "deletion_blocked": True,
            },
            "collaborators": {"bob": "write"},
            "deploy_keys": [{"id": 7, "title": "deploy", "read_only": True}],
            "actions": {"enabled": True, "default_workflow_permissions": "read"},
            "pull_request_target": [".github/workflows/entry-cancel-superseded.yml"],
            "open_secret_scanning_alerts": 0,
            "open_dependabot_alerts": 0,
        }
    },
}
RULES = [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {"type": "required_signatures"},
    {
        "type": "pull_request",
        "parameters": {
            "required_approving_review_count": 2,
            "require_code_owner_review": True,
            "dismiss_stale_reviews_on_push": True,
        },
    },
]


def parse_yaml(text):
    with tempfile.NamedTemporaryFile(
        "w", suffix=".yml", delete=False, encoding="utf-8"
    ) as handle:
        handle.write(text)
    try:
        return load_yaml_any(handle.name)
    finally:
        Path(handle.name).unlink()


def content(text):
    return {"content": base64.b64encode(text.encode()).decode()}


def responses(**overrides):
    values = {
        "/orgs/o/members?role=admin&per_page=100": [{"login": "alice"}],
        "/repos/o/r": {"default_branch": "main"},
        "/repos/o/r/branches/main/protection": None,
        "/repos/o/r/rules/branches/main?per_page=100": RULES,
        "/repos/o/r/collaborators?affiliation=direct&per_page=100": [
            {"login": "bob", "role_name": "write"}
        ],
        "/repos/o/r/keys?per_page=100": [
            {"id": 7, "title": "deploy", "read_only": True}
        ],
        "/repos/o/r/actions/permissions": {"enabled": True, "allowed_actions": "all"},
        "/repos/o/r/actions/permissions/workflow": {
            "default_workflow_permissions": "read"
        },
        "/repos/o/r/contents/.github/workflows?ref=main": [
            {
                "type": "file",
                "name": "entry-cancel-superseded.yml",
                "path": ".github/workflows/entry-cancel-superseded.yml",
            },
            {
                "type": "file",
                "name": "README.md",
                "path": ".github/workflows/README.md",
            },
        ],
        "/repos/o/r/contents/.github/workflows/entry-cancel-superseded.yml?ref=main": content(
            "on:\n  pull_request_target:\n"
        ),
        "/repos/o/r/secret-scanning/alerts?state=open&per_page=100": [],
        "/repos/o/r/dependabot/alerts?state=open&per_page=100": [],
    }
    values.update(overrides)
    return values


class FakeApi:
    token = "token"

    def __init__(self, values):
        self.values = values

    def _value(self, path):
        value = self.values[path]
        if isinstance(value, script.CheckError):
            raise value
        return value

    def get(self, path, missing_ok=False):
        return self._value(path)

    def get_all(self, path):
        return self._value(path)


def findings(values):
    return [
        event
        for event in script.run(FakeApi(values), git_github, EXPECTED)
        if event["gs_kind"] != "run"
    ]


__all__ = [
    "EXPECTED",
    "RULES",
    "SCOPE",
    "FakeApi",
    "content",
    "findings",
    "git_core",
    "git_github",
    "parse_yaml",
    "responses",
    "script",
]
