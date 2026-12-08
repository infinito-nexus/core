from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from ruamel.yaml.comments import CommentedMap

from cli.administration.inventory.credentials.vault import to_vault_block
from cli.administration.inventory.ruamel_io import dump_document, load_document
from utils.handler.vault import VaultHandler
from utils.roles.mapping import (
    ROLE_FILE_META_SECRETS,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TASKS_ROTATE,
    ROLE_FILE_VARS_MAIN,
)

APP = "web-app-fixture"

SCHEMA = """\
credentials:
  api_secret:
    description: "Shared secret the API checks"
    algorithm: random_hex_32
  webhook_secret:
    description: "HMAC key the webhooks are signed with"
    algorithm: random_hex_32
    rotation:
      previous: webhook_secret_old
      grace_days: 3
  webhook_secret_old:
    description: "Old webhook key, accepted until the rotation completes"
    default: ""
  seal_key:
    description: "Wraps the data store"
    algorithm: random_hex_32
    rotatable: false
  admin_token:
    description: "Supplied by the operator"
    algorithm: plain
  external_key:
    description: "Comes from group_vars"
    default: "{{ API.fixture.key }}"
  push:
    private:
      description: "VAPID private key"
      algorithm: vapid_private
"""

FILE_SECRET = """\
api_secret_file:
  type: secret
  source: "/etc/fixture/api-secret"
  mounts:
    - service: api
      target: /run/secrets/api
relay_conf:
  type: config
  source: "/etc/fixture/relay.conf"
"""

SWARM_DEVICES = """\
all:
  children:
    svc-swarm-node:
      hosts:
        localhost: {}
        worker-01: {}
"""

OLD_VALUES = {"api_secret": "old-api-value", "webhook_secret": "old-webhook-value"}


class FixtureProject:
    """
    Args:
        hook: ship ``tasks/rotate.yml`` in the fixture role.
        file_secret: mount a secret into a container as a file.
        swarm: the inventory puts two hosts into the swarm node group.
    """

    def __init__(
        self, *, hook: bool = False, file_secret: bool = False, swarm: bool = False
    ):
        self.root = Path(tempfile.mkdtemp())
        role = self.root / "roles" / APP
        files = {
            ROLE_FILE_VARS_MAIN: f"application_id: {APP}\n",
            ROLE_FILE_META_SECRETS: SCHEMA,
        }
        if hook:
            files[ROLE_FILE_TASKS_ROTATE] = "---\n[]\n"
        if file_secret:
            files[ROLE_FILE_META_VOLUMES] = FILE_SECRET
        for relative, content in files.items():
            (role / relative).parent.mkdir(parents=True, exist_ok=True)
            (role / relative).write_text(content, encoding="utf-8")

        self.inventory = self.root / "inventory"
        (self.inventory / "host_vars").mkdir(parents=True)
        (self.inventory / "devices.yml").write_text(
            SWARM_DEVICES if swarm else "all: {}\n", encoding="utf-8"
        )
        self.password = self.inventory / ".password"
        self.password.write_text("fixture-vault-password\n", encoding="utf-8")
        self.vault = VaultHandler(str(self.password))

        credentials = CommentedMap()
        for name, value in OLD_VALUES.items():
            credentials[name] = to_vault_block(self.vault, value, name)
        credentials["webhook_secret_old"] = ""
        document = CommentedMap(
            {"applications": {APP: {"secrets": {"credentials": credentials}}}}
        )
        dump_document(self.host_vars, document)

    @property
    def host_vars(self) -> Path:
        return self.inventory / "host_vars" / "localhost.yml"

    def inventory_bytes(self) -> bytes:
        return self.host_vars.read_bytes()  # nocheck: cache-read  tempdir

    def document(self) -> CommentedMap:
        return load_document(self.host_vars)

    def plaintext(self, name: str, document: CommentedMap | None = None) -> str:
        """
        Args:
            name: credential key below ``credentials``.
            document: the document to read; the file on disk when omitted.

        Returns:
            The decrypted fixture value.
        """
        document = document if document is not None else self.document()
        value = document["applications"][APP]["secrets"]["credentials"][name]
        return self.vault.decrypt_string(str(value))

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
