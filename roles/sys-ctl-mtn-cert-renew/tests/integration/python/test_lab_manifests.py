# covers: roles/sys-ctl-mtn-cert-renew/tests/integration/python/_lab.py roles/svc-prx-openresty/** utils/kubernetes/**
"""What the drill on three servers brings into its cluster, without a cluster."""

from __future__ import annotations

import base64
import tempfile
import unittest
from pathlib import Path

from utils.roles.entity.name import entity_name

from ._lab import CHAIN, KEY, PROXY, proxy_manifests
from ._visitors import DOMAIN


class TestLabManifests(unittest.TestCase):
    def test_every_server_gets_a_proxy_with_the_certificate_of_the_drill(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch, DOMAIN)
            folder.mkdir()
            for name in (CHAIN, KEY):
                (folder / name).write_text(f"drill {name}")
            rendered = proxy_manifests(Path(scratch))
        workloads = {
            (item["kind"], item["metadata"]["name"])
            for wave in rendered.waves
            for item in wave
        }
        self.assertIn(("DaemonSet", entity_name(PROXY)), workloads)
        stored = {
            base64.b64decode(value).decode()
            for item in rendered.base
            if item["kind"] == "Secret"
            for value in item["data"].values()
        }
        self.assertLessEqual({f"drill {CHAIN}", f"drill {KEY}"}, stored)


if __name__ == "__main__":
    unittest.main()
