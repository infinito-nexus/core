import importlib.util
import unittest

from ansible.errors import AnsibleFilterError

from . import PROJECT_ROOT


def _load_filter():
    path = PROJECT_ROOT / "roles" / "sys-hostname" / "filter_plugins" / "etc_hosts.py"
    spec = importlib.util.spec_from_file_location("sys_hostname_etc_hosts", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()["etc_hosts_lines"]


etc_hosts_lines = _load_filter()


class TestEtcHostsLines(unittest.TestCase):
    def test_the_defaults_manage_nothing(self):
        self.assertEqual(etc_hosts_lines([], []), [])

    def test_self_resolve_and_entries_render_one_line_each(self):
        lines = etc_hosts_lines(
            [{"ip": "192.168.178.20", "names": ["nas.lan"]}],
            ["hotel.domodekosmopolitoj"],
        )
        self.assertEqual(
            [line.split()[0] for line in lines], ["192.168.178.20", "127.0.0.1"]
        )

    def test_an_invalid_entry_fails_naming_the_config_path(self):
        with self.assertRaises(AnsibleFilterError) as caught:
            etc_hosts_lines([{"ip": "nas", "names": ["nas.lan"]}], [])
        self.assertIn(
            "applications.sys-hostname.services.hosts.entries[0].ip",
            str(caught.exception),
        )


if __name__ == "__main__":
    unittest.main()
