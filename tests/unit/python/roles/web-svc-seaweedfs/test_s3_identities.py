from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT

TEMPLATE = "roles/web-svc-seaweedfs/templates/s3.json.j2"


def _consumer(bucket: str, *, public: bool, object_acl: bool) -> dict:
    return {
        "bucket": bucket,
        "access_key": bucket,
        "secret_key": f"{bucket}-secret",
        "public": public,
        "object_acl": object_acl,
    }


def _identities(consumers: dict[str, dict]) -> dict[str, list[str]]:
    """
    Args:
        consumers: what lookup('objstore', <role>) answers per consumer role.

    Returns:
        The actions of every rendered identity, keyed by identity name.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["to_nice_json"] = lambda value: json.dumps(value, indent=4)

    def lookup(name, *args):
        if name == "objstore_consumers":
            return list(consumers)
        return consumers[args[0]]

    env.globals["lookup"] = lookup
    rendered = env.get_template(TEMPLATE).render(
        SEAWEEDFS_ADMIN_ACCESS_KEY="admin", SEAWEEDFS_ADMIN_SECRET_KEY="admin-secret"
    )
    return {
        identity["name"]: identity["actions"]
        for identity in json.loads(rendered)["identities"]
    }


class TestAnonymousRead(unittest.TestCase):
    def test_public_consumer_gets_anonymous_bucket_read(self):
        identities = _identities(
            {"web-app-foo": _consumer("foo", public=True, object_acl=False)}
        )
        self.assertIn("Read:foo", identities["anonymous"])

    def test_object_acl_consumer_gets_no_anonymous_bucket_read(self):
        identities = _identities(
            {
                "web-app-foo": _consumer("foo", public=True, object_acl=False),
                "web-app-tube": _consumer("tube", public=True, object_acl=True),
            }
        )
        self.assertNotIn("Read:tube", identities["anonymous"])
        self.assertIn("Read:foo", identities["anonymous"])

    def test_no_anonymous_identity_without_anonymous_grant(self):
        identities = _identities(
            {"web-app-tube": _consumer("tube", public=True, object_acl=True)}
        )
        self.assertNotIn("anonymous", identities)

    def test_object_acl_consumer_keeps_its_signed_access(self):
        identities = _identities(
            {"web-app-tube": _consumer("tube", public=True, object_acl=True)}
        )
        self.assertIn("Read:tube", identities["web-app-tube"])
        self.assertIn("WriteAcp:tube", identities["web-app-tube"])


if __name__ == "__main__":
    unittest.main()
