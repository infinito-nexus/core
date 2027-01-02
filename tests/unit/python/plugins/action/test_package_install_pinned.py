# covers: ansible.cfg meta/distros.yml
import base64
import re
import unittest
import unittest.mock as mock

from ansible.errors import AnsibleActionFail
from ansible.parsing.dataloader import DataLoader
from ansible.playbook.task import Task
from ansible.template import Templar

from plugins.action.package_install import ActionModule
from tests.utils.openpgp_keys import Keyring
from utils.packages.calls import EXTERNAL_FETCH, STATE_ABSENT, STATE_PRESENT
from utils.packages.outcome import aggregate
from utils.packages.schema import PackageSpec

APT = {"pkg_mgr": "apt", "os_family": "Debian"}
KEY_URL = "https://packages.example.org/key.asc"
KEY_FILE = "/etc/apt/keyrings/example.asc"
SOURCE_FILE = "/etc/apt/sources.list.d/example.sources"
SKIPPED_IN_CHECK_MODE = {"ansible.builtin.command", "ansible.builtin.uri"}


def _order(version: str) -> list[int]:
    return [int(part) for part in re.findall(r"\d+", version)]


class _AptHost:
    """A Debian host reduced to one package, its hold and its files.

    Args:
        installed: the installed version, None when the package is missing.
        offered: the versions the source has.
        held: whether the package is on hold.
        served: what the vendor answers under the key's address.
    """

    def __init__(self, installed=None, offered=(), held=False, served=None):
        self.installed = installed
        self.offered = offered
        self.held = held
        self.served = served
        self.status = -1
        self.files = {}
        self.modules = []
        self.task = None

    def execute(self, module_name, module_args, **_kwargs):
        self.modules.append(module_name)
        if self.task.check_mode and module_name in SKIPPED_IN_CHECK_MODE:
            return {"skipped": True, "changed": False}
        handler = getattr(self, "_" + module_name.rsplit(".", maxsplit=1)[-1])
        return handler(module_args)

    def _command(self, args):
        argv = args["argv"]
        if argv[:2] == ["dpkg", "--compare-versions"]:
            return {"rc": 0 if _order(argv[2]) > _order(argv[4]) else 1}
        if self.installed is None:
            missing = f"dpkg-query: no packages found matching {argv[-1]}"
            return {"rc": 1, "stdout": "", "stderr": missing}
        want = "h" if self.held else "i"
        return {"rc": 0, "stdout": f"{self.installed}\t{want}i ", "stderr": ""}

    def _dpkg_selections(self, args):
        held = args["selection"] == "hold"
        changed, self.held = held != self.held, held
        return {"changed": changed}

    def _apt(self, args):
        name, equals, version = args["name"][0].partition("=")
        if args["state"] == STATE_ABSENT:
            wanted = None
        elif equals and version not in self.offered:
            return {
                "failed": True,
                "msg": f"no available installation candidate for {name}={version}",
            }
        else:
            wanted = version or self.offered[-1]
        if wanted == self.installed:
            return {"changed": False}
        if self.held:
            return {"failed": True, "msg": "Held packages were changed"}
        self.installed = wanted
        return {"changed": True}

    def _slurp(self, args):
        text = self.files.get(args["src"])
        if text is None:
            return {"failed": True, "msg": "file not found"}
        return {"content": base64.b64encode(text.encode()).decode()}

    def _uri(self, args):
        if self.served is None or args["url"] != KEY_URL:
            msg = f"Status code was {self.status}"
            return {"failed": True, "status": self.status, "msg": msg}
        return {"changed": False, "content": self.served}

    def copy(self, args, _task_vars):
        self.modules.append("ansible.builtin.copy")
        changed = self.files.get(args["dest"]) != args["content"]
        self.files[args["dest"]] = args["content"]
        return {"changed": changed}


class _OnAptHost(unittest.TestCase):
    def setUp(self):
        sleep = mock.patch("plugins.action.package_install.time.sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def _run(
        self,
        host,
        *specs,
        state=STATE_PRESENT,
        variables=None,
        check=False,
    ):
        host.modules.clear()
        action = ActionModule.__new__(ActionModule)
        action._task = host.task = mock.Mock(args={}, check_mode=check)
        action._connection = mock.Mock(become=None, transport="local")
        action._display = mock.Mock()
        action._templar = Templar(loader=DataLoader(), variables=variables or {})
        action._execute_module = mock.Mock(side_effect=host.execute)
        action._copy = mock.Mock(side_effect=host.copy)
        plans = [action._plan_for(spec, state, APT["os_family"]) for spec in specs]
        results = action._run_plans(plans, {}, APT)
        self.warnings = action._display.warning
        self.assertIs(action._task.check_mode, check)
        return aggregate(results, [], "debian")


class TestPinnedInstall(_OnAptHost):
    def _spec(self, version, allow_downgrade=False):
        return PackageSpec(
            ("example",), version=version, allow_downgrade=allow_downgrade
        )

    def _install(self, host, version, **further):
        return self._run(host, self._spec(version), **further)

    def test_the_first_run_installs_and_holds_and_the_second_changes_nothing(self):
        host = _AptHost(offered=("1.0-1", "1.1-1"))
        self.assertTrue(self._install(host, "1.0-1")["changed"])
        self.assertEqual((host.installed, host.held), ("1.0-1", True))
        self.assertFalse(self._install(host, "1.0-1")["changed"])
        self.assertNotIn("ansible.builtin.apt", host.modules)

    def test_a_changed_version_moves_a_held_package_up_and_holds_it_again(self):
        host = _AptHost("1.0-1", offered=("1.0-1", "1.1-1"), held=True)
        self.assertTrue(self._install(host, "1.1-1")["changed"])
        self.assertEqual((host.installed, host.held), ("1.1-1", True))

    def test_moving_down_fails_with_both_versions_and_touches_nothing(self):
        host = _AptHost("1.1-1", offered=("1.0-1", "1.1-1"), held=True)
        result = self._install(host, "1.0-1")
        self.assertTrue(result["failed"])
        self.assertIn("1.1-1", result["msg"])
        self.assertIn("1.0-1", result["msg"])
        self.assertEqual((host.installed, host.held), ("1.1-1", True))
        self.assertEqual(set(host.modules), {"ansible.builtin.command"})

    def test_the_switch_moves_it_down(self):
        for switch in (True, "{{ down }}"):
            with self.subTest(switch=switch):
                host = _AptHost("1.1-1", offered=("1.0-1", "1.1-1"), held=True)
                result = self._run(
                    host, self._spec("1.0-1", switch), variables={"down": True}
                )
                self.assertTrue(result["changed"])
                self.assertEqual((host.installed, host.held), ("1.0-1", True))

    def test_an_unknown_version_fails_by_name_and_leaves_the_package_held(self):
        host = _AptHost("1.0-1", offered=("1.0-1",), held=True)
        result = self._install(host, "9.9-1")
        self.assertTrue(result["failed"])
        self.assertIn("example 9.9-1", result["msg"])
        self.assertIn("no available installation candidate", result["msg"])
        self.assertEqual((host.installed, host.held), ("1.0-1", True))
        self.assertEqual(self.sleep.call_count, EXTERNAL_FETCH.attempts - 1)

    def test_nothing_else_is_installed_after_a_pinned_package_failed(self):
        for name, later in (
            ("plain", PackageSpec(("example",))),
            ("pinned", self._spec("1.1-1")),
        ):
            with self.subTest(later=name):
                host = _AptHost(offered=("1.0-1", "1.1-1"))
                result = self._run(host, self._spec("9.9-1"), later)
                self.assertTrue(result["failed"])
                self.assertIsNone(host.installed)

    def test_an_unknown_version_of_a_missing_package_holds_nothing(self):
        host = _AptHost(offered=("1.0-1",))
        self.assertTrue(self._install(host, "9.9-1")["failed"])
        self.assertEqual((host.installed, host.held), (None, False))

    def test_a_hold_lifted_by_hand_comes_back(self):
        host = _AptHost("1.0-1", offered=("1.0-1",))
        self.assertTrue(self._install(host, "1.0-1")["changed"])
        self.assertTrue(host.held)

    def test_the_version_is_rendered_with_the_tasks_variables(self):
        host = _AptHost(offered=("1.0-1", "1.1-1"))
        self._install(host, "{{ server }}-1", variables={"server": "1.0"})
        self.assertEqual(host.installed, "1.0-1")

    def test_a_rendered_version_that_is_not_exact_never_reaches_apt(self):
        host = _AptHost(offered=("1.0-1",))
        for server in ("", "latest", "1.*", 1.10):
            with self.subTest(server=server):
                with self.assertRaisesRegex(AnsibleActionFail, "example: version"):
                    self._install(host, "{{ server }}", variables={"server": server})
                self.assertEqual(host.modules, [])

    def test_a_switch_that_renders_to_no_boolean_is_refused(self):
        host = _AptHost("1.1-1", offered=("1.0-1",))
        with self.assertRaisesRegex(AnsibleActionFail, "example: allow_downgrade"):
            self._run(
                host, self._spec("1.0-1", "{{ down }}"), variables={"down": "perhaps"}
            )
        self.assertEqual(host.modules, [])

    def test_check_mode_reads_the_host_and_changes_nothing(self):
        host = _AptHost("1.0-1", offered=("1.1-1",), held=True)
        self.assertTrue(self._install(host, "1.1-1", check=True)["changed"])
        self.assertTrue(self._install(host, "0.9-1", check=True)["failed"])
        self.assertFalse(self._install(host, "1.0-1", check=True)["changed"])
        self.assertEqual((host.installed, host.held), ("1.0-1", True))

    def test_removing_a_held_package_needs_no_version(self):
        host = _AptHost("1.0-1", offered=("1.0-1",), held=True)
        result = self._run(host, self._spec("{{ undefined }}"), state=STATE_ABSENT)
        self.assertNotIn("failed", result)
        self.assertEqual((host.installed, host.held), (None, False))


class TestSignedSource(_OnAptHost):
    @classmethod
    def setUpClass(cls):
        cls.keyring = Keyring(cls)
        cls.known = cls.keyring.make("Known <known@vendor.example>", "ed25519")
        cls.other = cls.keyring.make("Other <other@vendor.example>", "ed25519")

    def _spec(self, fingerprint):
        return PackageSpec(
            ("example",),
            version="1.0-1",
            repo={
                "name": "example",
                "description": "Example packages",
                "baseurl": "https://packages.example.org/apt/",
                "gpgkey": KEY_URL,
                "fingerprint": fingerprint,
                "suite": "stable",
                "components": ["main"],
            },
        )

    def _host(self, *served):
        return _AptHost(offered=("1.0-1",), served=self.keyring.export(*served))

    def test_the_known_key_opens_the_source_and_the_second_run_changes_nothing(self):
        host = self._host(self.known)
        self.assertTrue(self._run(host, self._spec(self.known))["changed"])
        self.assertEqual(host.installed, "1.0-1")
        self.assertIn(f"Signed-By: {KEY_FILE}\n", host.files[SOURCE_FILE])
        self.assertFalse(self._run(host, self._spec(self.known))["changed"])

    def test_a_new_subkey_of_the_known_key_reaches_the_host(self):
        host = self._host(self.known)
        self._run(host, self._spec(self.known))
        self.keyring.gpg(
            "--passphrase", "", "--quick-add-key", self.known, "ed25519", "sign", "0"
        )
        host.served = self.keyring.export(self.known)
        self.assertTrue(self._run(host, self._spec(self.known))["changed"])
        self.assertEqual(host.files[KEY_FILE], host.served)

    def test_the_key_on_the_host_serves_while_the_vendor_does_not_answer(self):
        host = self._host(self.known)
        self._run(host, self._spec(self.known))
        self.warnings.assert_not_called()
        host.served = None
        self.assertEqual(self._run(host, self._spec(self.known)).get("changed"), False)
        self.assertIn(KEY_URL, self.warnings.call_args.args[0])
        host.files[KEY_FILE] = self.keyring.export(self.other)
        self.assertTrue(self._run(host, self._spec(self.known))["failed"])

    def test_only_silence_of_the_vendor_keeps_the_key_on_the_host_in_use(self):
        host = self._host(self.known)
        self._run(host, self._spec(self.known))
        host.served = None
        for status, stops in (
            (-1, False),
            (429, False),
            (503, False),
            (403, True),
            (404, True),
            (410, True),
        ):
            with self.subTest(status=status):
                host.status = status
                result = self._run(host, self._spec(self.known))
                self.assertIs(result.get("failed", False), stops)
                self.assertIs(str(status) in result.get("msg", ""), stops)

    def test_check_mode_fetches_no_key_and_writes_none(self):
        host = self._host(self.known)
        result = self._run(host, self._spec(self.known), check=True)
        self.assertNotIn("failed", result)
        self.assertNotIn(KEY_FILE, host.files)

    def test_a_wrong_or_further_key_stops_before_anything_is_written(self):
        for served in ((self.other,), (self.known, self.other)):
            with self.subTest(served=served):
                host = self._host(*served)
                result = self._run(host, self._spec(self.known))
                self.assertTrue(result["failed"])
                self.assertIn(KEY_URL, result["msg"])
                self.assertIn(self.other, result["msg"])
                self.assertEqual((host.files, host.installed), ({}, None))

    def test_a_key_changed_on_the_host_is_replaced(self):
        host = self._host(self.known)
        host.files[KEY_FILE] = self.keyring.export(self.other)
        self.assertNotIn("failed", self._run(host, self._spec(self.known)))
        self.assertEqual(host.files[KEY_FILE].strip(), host.served.strip())

    def test_a_vendor_that_does_not_answer_stops_the_install(self):
        host = _AptHost(offered=("1.0-1",))
        self.assertTrue(self._run(host, self._spec(self.known))["failed"])
        self.assertIsNone(host.installed)


class TestCopy(unittest.TestCase):
    def test_the_copy_action_gets_the_content_and_its_result_comes_back(self):
        action = ActionModule.__new__(ActionModule)
        action._task = Task.load({"package_install": {"id": "example"}})
        action._shared_loader_obj = mock.Mock()
        for name in ("_connection", "_play_context", "_loader", "_templar"):
            setattr(action, name, None)
        get = action._shared_loader_obj.action_loader.get
        get.return_value.run.return_value = {"changed": True}
        args = {"dest": KEY_FILE, "content": "key"}
        self.assertEqual(action._copy(args, {"some": "variable"}), {"changed": True})
        self.assertEqual(get.call_args.kwargs["task"].args, args)
        self.assertEqual(action._task.args, {"id": "example"})
        get.return_value.run.assert_called_once_with(task_vars={"some": "variable"})


if __name__ == "__main__":
    unittest.main()
