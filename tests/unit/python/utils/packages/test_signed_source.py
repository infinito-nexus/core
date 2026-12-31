# covers: meta/distros.yml
import base64
import unittest

from utils.packages.calls import GENERIC_PACKAGE, STATE_ABSENT, STATE_PRESENT
from utils.packages.installed import query_argv
from utils.packages.pin import PINNED_PACKAGE
from utils.packages.plan import build_plan, merge_plans
from utils.packages.schema import PackageSpec
from utils.packages.signed_source import SIGNING_KEY, stored_text

YUM_SOURCE = {
    "name": "example",
    "description": "Example packages",
    "baseurl": "https://packages.example.org/yum/",
    "gpgkey": "https://packages.example.org/key.asc",
    "fingerprint": "0123456789ABCDEF0123456789ABCDEF01234567",
}
APT_SOURCE = {**YUM_SOURCE, "suite": "stable", "components": ["main", "extra"]}


def _plan(repo, version=None):
    return build_plan(
        PackageSpec(("example",), repo=repo, version=version), STATE_PRESENT
    )


class TestSignedSourcePlan(unittest.TestCase):
    def test_the_key_comes_before_the_source_and_the_source_before_the_install(self):
        for repo, source in (
            (APT_SOURCE, "ansible.builtin.copy"),
            (YUM_SOURCE, "ansible.builtin.yum_repository"),
        ):
            for version, install in ((None, GENERIC_PACKAGE), ("1-1", PINNED_PACKAGE)):
                with self.subTest(source=source, version=version):
                    self.assertEqual(
                        [call.module for call in _plan(repo, version)],
                        [SIGNING_KEY, source, install],
                    )

    def test_apt_trusts_only_the_file_the_checked_key_is_written_to(self):
        key, source, _install = _plan(APT_SOURCE)
        fields = dict(
            line.split(": ", maxsplit=1) for line in source.args["content"].splitlines()
        )
        self.assertEqual(fields["Signed-By"], key.args["dest"])
        self.assertEqual(fields["URIs"], APT_SOURCE["baseurl"])
        self.assertEqual(fields["Components"], "main extra")
        self.assertTrue(source.args["dest"].endswith(".sources"))

    def test_yum_checks_packages_against_the_checked_key_and_not_the_vendors_url(self):
        key, source, _install = _plan(YUM_SOURCE)
        self.assertEqual(source.args["gpgkey"], f"file://{key.args['dest']}")
        self.assertIs(source.args["gpgcheck"], True)

    def test_an_unpinned_install_reads_the_new_source_but_still_asks_the_host(self):
        install = _plan(APT_SOURCE)[-1]
        self.assertTrue(install.args["update_cache"])
        self.assertIsNotNone(query_argv(install, "apt"))

    def test_a_signed_source_is_never_merged_into_the_shared_transaction(self):
        plain = build_plan(PackageSpec(("curl",)), STATE_PRESENT)
        signed = _plan(APT_SOURCE)
        self.assertEqual(merge_plans([signed, plain]), [plain, signed])

    def test_a_pinned_package_is_removed_through_its_hold(self):
        plan = build_plan(PackageSpec(("example",), version="1-1"), STATE_ABSENT)
        self.assertEqual([call.module for call in plan], [PINNED_PACKAGE])


class TestStoredText(unittest.TestCase):
    def test_a_file_on_the_host_is_read(self):
        content = base64.b64encode(b"key\n").decode()
        self.assertEqual(stored_text({"content": content}), "key\n")

    def test_everything_else_counts_as_no_file(self):
        binary = base64.b64encode(b"\x99\x01").decode()
        for result in ({"failed": True}, {}, {"content": "%"}, {"content": binary}):
            with self.subTest(result=result):
                self.assertIsNone(stored_text(result))


if __name__ == "__main__":
    unittest.main()
