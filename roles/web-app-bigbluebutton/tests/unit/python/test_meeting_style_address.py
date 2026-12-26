# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from plugins.lookup.cdn import _cdn_paths, _to_url_tree
from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

APP = "web-app-bigbluebutton"
MEETING = f"roles/{APP}/templates/meeting.css.j2"
SHARED = "roles/sys-front-inj-design/templates/css"
BLUE = "#001f3f"
GREEN = "#0b6e4f"
SANS = {"import_url": "", "type": "sans-serif"}
SERIF = {"import_url": "", "type": "serif"}
FIRST_CLONE = 1_000_000_000
SECOND_CLONE = 1_700_000_000


class _Cdn(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        paths = _cdn_paths("/nonexistent/infinito/cdn", terms[0], "latest")
        urls = _to_url_tree(paths, paths["root"], "https://cdn.example.org")
        return [{**paths, "urls": urls}]


class _Config(LookupBase):
    def __init__(self, base_color, font):
        super().__init__()
        self._settings = {
            "services.design.colors.base": base_color,
            "services.design.font": font,
        }

    def run(self, terms, variables=None, **kwargs):
        return [self._settings[terms[1]]]


def clone(target: Path, moment: int) -> Path:
    """
    Args:
        target: the empty folder that becomes the tree.
        moment: the time every file of the tree gets, in epoch seconds.

    Returns:
        ``target``, holding the stylesheets the meeting client loads.
    """
    shutil.copytree(PROJECT_ROOT / SHARED, target / SHARED)
    (target / MEETING).parent.mkdir(parents=True)
    shutil.copyfile(PROJECT_ROOT / MEETING, target / MEETING)
    for sheet in [target / MEETING, *(target / SHARED).iterdir()]:
        os.utime(sheet, (moment, moment))
    return target


def address(root: Path, base_color: str, font: dict) -> str:
    """
    Args:
        root: the tree the deploy runs from.
        base_color: the base color of the corporate design.
        font: the font of the corporate design.

    Returns:
        The rendered ``BBB_MEETING_STYLE_URL``.
    """
    loader = DataLoader()
    loader.set_basedir(str(root))
    declared = loader.load_from_file(
        str(PROJECT_ROOT / "roles" / APP / ROLE_FILE_VARS_MAIN),
        trusted_as_template=True,
    )
    stubs = {"cdn": _Cdn(), "config": _Config(base_color, font)}
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        return stubs[name] if name in stubs else real_get(name, *args, **kwargs)

    variables = {
        **declared,
        "application_id": APP,
        "playbook_dir": str(root),
        "ansible_search_path": [str(root / "roles" / APP), str(root)],
    }
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
        return Templar(loader=loader, variables=variables).template(
            declared["BBB_MEETING_STYLE_URL"]
        )


class TestMeetingStyleAddress(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.first = clone(Path(self._tmp.name) / "first", FIRST_CLONE)
        self.second = clone(Path(self._tmp.name) / "second", SECOND_CLONE)
        self.address = address(self.first, BLUE, SANS)

    def test_a_fresh_clone_keeps_the_address(self) -> None:
        self.assertEqual(address(self.second, BLUE, SANS), self.address)

    def test_one_more_byte_in_a_loaded_sheet_changes_the_address(self) -> None:
        for source in (MEETING, f"{SHARED}/default.css.j2", f"{SHARED}/tokens.css.j2"):
            with self.subTest(source=source):
                with (self.first / source).open("a", encoding="utf-8") as sheet:
                    sheet.write("/**/")
                changed = address(self.first, BLUE, SANS)
                self.assertNotEqual(changed, self.address)
                self.address = changed

    def test_a_setting_of_the_shared_sheet_changes_the_address(self) -> None:
        for base_color, font in ((GREEN, SANS), (BLUE, SERIF)):
            with self.subTest(base_color=base_color, font=font):
                self.assertNotEqual(address(self.first, base_color, font), self.address)


if __name__ == "__main__":
    unittest.main()
