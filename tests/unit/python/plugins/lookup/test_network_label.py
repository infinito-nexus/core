# covers: ansible.cfg meta/categories.yml plugins/lookup/network_label.py roles/web-app-stalwart/vars/main.yml utils/__init__.py utils/cache/__init__.py utils/cache/yaml.py utils/networks/probe.py utils/roles/__init__.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py
from __future__ import annotations

import importlib.util
import json
import unittest

from ansible.errors import AnsibleError

from . import PROJECT_ROOT

KEY = "com.docker.compose.network"


def _load_lookup():
    spec = importlib.util.spec_from_file_location(
        "lookup_network_label",
        str(PROJECT_ROOT / "plugins/lookup/network_label.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod.LookupModule


def _probe(*networks):
    return {"rc": 0, "stdout_lines": [json.dumps(network) for network in networks]}


class TestNetworkLabelLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.LookupModule = _load_lookup()

    def _label(self, probe):
        return self.LookupModule().run([probe, "web-app-stalwart", KEY])

    def test_the_compose_key_an_older_compose_layout_stamped_is_read(self):
        labels = (
            "com.docker.compose.config-hash=b53d,com.docker.compose.network=default,"
            "com.docker.compose.project=stalwart,com.docker.compose.version=5.8.1"
        )
        probe = _probe({"Name": "stalwart", "Driver": "bridge", "Labels": labels})
        self.assertEqual(self._label(probe), ["default"])

    def test_a_sibling_listed_first_does_not_shadow_the_exact_name(self):
        probe = _probe(
            {"Name": "stalwart_default", "Labels": f"{KEY}=default"},
            {"Name": "stalwart", "Labels": f"{KEY}=stalwart"},
        )
        self.assertEqual(self._label(probe), ["stalwart"])

    def test_a_network_without_the_label_gives_nothing(self):
        probe = _probe({"Name": "stalwart", "Labels": ""})
        self.assertEqual(self._label(probe), [""])

    def test_no_network_gives_nothing(self):
        self.assertEqual(self._label(_probe()), [""])

    def test_an_unparsable_line_is_rejected(self):
        with self.assertRaises(AnsibleError):
            self._label({"rc": 0, "stdout_lines": ["not json"]})

    def test_a_wrong_term_count_is_rejected(self):
        with self.assertRaises(AnsibleError):
            self.LookupModule().run([_probe(), "web-app-stalwart"])


if __name__ == "__main__":
    unittest.main()
