# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar, trust_as_template

from plugins.lookup.cdn import SAME_ORIGIN_PATH, _cdn_paths, _to_url_tree
from utils.cache.files import PROJECT_ROOT, read_text
from utils.design.cosmos import FLAVOR_FULL, SERVICE_KEY
from utils.domains.default_primary import default_domain_primary
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

COSMOS = "web-app-cst-cosmos"
DOMAIN = default_domain_primary()
DESIGN = "sys-front-inj-design"
DASHBOARD = "sys-front-inj-dashboard"
LOGOUT = "sys-front-inj-logout"
RUN_ONCE_TASKS = {
    DESIGN: "00_core.yml",
    DASHBOARD: "00_core.yml",
    LOGOUT: "01_deploy.yml",
}
SNIPPETS = (
    f"roles/{DESIGN}/templates/top_sub.j2",
    f"roles/{DESIGN}/templates/head_sub.j2",
    f"roles/{DASHBOARD}/templates/head_sub.j2",
    f"roles/{LOGOUT}/templates/head_sub.j2",
)
COSMOS_SOURCES = {
    f"roles/{COSMOS}/files/javascript/cosmos.mjs": 'import "./astro/sky.js";\n',
    f"roles/{COSMOS}/files/javascript/astro/sky.js": "export const sky = 1;\n",
    f"roles/{COSMOS}/{ROLE_FILE_VARS_MAIN}": "COSMOS_STAMP: release\n",
}
CHANGED_ADDRESS = {
    f"roles/{DESIGN}/templates/css/layer.css.j2": "layer.css",
    f"roles/{DESIGN}/templates/css/default.css.j2": "default.css",
    f"roles/{DESIGN}/templates/css/tokens.css.j2": "default.css",
    f"roles/{DESIGN}/templates/css/bootstrap.css.j2": "bootstrap.css",
    f"roles/{DASHBOARD}/templates/iframe-handler.js.j2": "iframe-handler.js",
    f"roles/{LOGOUT}/files/javascript/logout.js": "logout.js",
    **dict.fromkeys(COSMOS_SOURCES, "cosmos.js"),
}
ADDRESS = re.compile(r'(?:href|src)="[^"?]*/([^"/?]+)\?([^"]+)"')
FIRST_CLONE = 1_000_000_000
SECOND_CLONE = 1_700_000_000
BLUE = "#001f3f"
GREEN = "#0b6e4f"


class _Stub(LookupBase):
    def __init__(self, answer):
        super().__init__()
        self._answer = answer

    def run(self, terms, variables=None, **kwargs):
        return [self._answer(*terms)]


def _cdn(application_id):
    paths = _cdn_paths("/nonexistent/infinito/cdn", application_id, "latest")
    return {
        **paths,
        "urls": _to_url_tree(paths, paths["root"], f"https://cdn.{DOMAIN}"),
        "relative_urls": _to_url_tree(paths, paths["root"], SAME_ORIGIN_PATH),
    }


def clone(target: Path, moment: int) -> Path:
    """
    Args:
        target: the empty folder that becomes the tree.
        moment: the time every file of the tree gets, in epoch seconds.

    Returns:
        ``target``, holding the injecting roles and a small cosmos role.
    """

    def copy(source: str, destination: str) -> None:
        shutil.copyfile(source, destination)
        os.utime(destination, (moment, moment))

    for role in RUN_ONCE_TASKS:
        shutil.copytree(
            PROJECT_ROOT / "roles" / role,
            target / "roles" / role,
            ignore=shutil.ignore_patterns("tests", "__pycache__"),
            copy_function=copy,
        )
    for source, content in COSMOS_SOURCES.items():
        path = target / source
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        os.utime(path, (moment, moment))
    return target


def lookups(base_color: str, debug: bool) -> unittest.mock._patch:
    """
    Args:
        base_color: the base color of the corporate design.
        debug: whether the dashboard injection runs in debug mode.

    Returns:
        A patch that answers the lookups which need an inventory; every other
        lookup stays the real one.
    """
    config = {
        "services.design.colors.base": base_color,
        "services.design.font": {"import_url": "", "type": "sans-serif"},
        "services.cosmos.hotkey": None,
    }
    design = {"bootstrap": True, "cosmos": COSMOS, "cosmos_flavor": FLAVOR_FULL}
    stubs = {
        "cdn": _cdn,
        "config": lambda _application_id, path, *_default: config[path],
        "debug": lambda _role: debug,
        "design": lambda _application_id: design,
        "service_registry": lambda _mode: [{"id": SERVICE_KEY, "role": COSMOS}],
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name in stubs:
            return _Stub(stubs[name])
        return real_get(name, *args, **kwargs)

    return unittest.mock.patch.object(lookup_loader, "get", side_effect=get)


def run_once(role: str, loader: DataLoader, variables: dict) -> dict:
    """
    Args:
        role: the injecting role whose run-once tasks set the facts.
        loader: the loader of the tree the deploy runs from.
        variables: the variables and facts known so far.

    Returns:
        ``variables`` with the vars of the role and the facts of its tasks.
    """
    role_dir = Path(variables["playbook_dir"]) / "roles" / role
    scope = {
        **variables,
        **loader.load_from_file(
            str(role_dir / ROLE_FILE_VARS_MAIN), trusted_as_template=True
        ),
        "ansible_search_path": [str(role_dir), variables["playbook_dir"]],
    }
    tasks = loader.load_from_file(
        str(role_dir / "tasks" / RUN_ONCE_TASKS[role]), trusted_as_template=True
    )
    for task in (task for task in tasks if "set_fact" in task):
        templar = Templar(loader=loader, variables=scope)
        rounds = (
            [
                {task["loop_control"]["loop_var"]: i}
                for i in templar.template(task["loop"])
            ]
            if "loop" in task
            else [{}]
        )
        for item in rounds:
            templar = Templar(loader=loader, variables={**scope, **item})
            scope.update(templar.template(task["set_fact"]))
    return scope


def page(root: Path, base_color: str, debug: bool) -> str:
    """
    Args:
        root: the tree the deploy runs from.
        base_color: the base color of the corporate design.
        debug: whether the dashboard injection runs in debug mode.

    Returns:
        The snippets the roles inject into one page, rendered after their
        run-once facts and joined.
    """
    loader = DataLoader()
    loader.set_basedir(str(root))
    variables = {
        "playbook_dir": str(root),
        "application_id": "web-svc-html",
        "domain": f"html.{DOMAIN}",
        "DOMAIN_PRIMARY": DOMAIN,
        "HOST_TIMEZONE": "Europe/Berlin",
        "app_style_present": False,
        "design_js_one_liner": "",
        "design_config_json": "",
    }
    with lookups(base_color, debug):
        for role in RUN_ONCE_TASKS:
            variables = run_once(role, loader, variables)
        return "".join(
            Templar(loader=loader, variables=variables).template(
                trust_as_template(read_text(str(root / snippet)))
            )
            for snippet in SNIPPETS
        )


def changed_addresses(before: str, after: str) -> set[str]:
    """
    Args:
        before: one rendered page.
        after: another rendered page.

    Returns:
        The names of the files whose query differs between the pages.
    """
    old, new = (dict(ADDRESS.findall(html)) for html in (before, after))
    return {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}


class TestAddressesFollowContent(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.first = clone(Path(self._tmp.name) / "first", FIRST_CLONE)
        self.second = clone(Path(self._tmp.name) / "second", SECOND_CLONE)
        self.page = page(self.first, BLUE, False)

    def test_every_injected_file_carries_a_version(self) -> None:
        self.assertEqual(
            {name for name, _query in ADDRESS.findall(self.page)},
            set(CHANGED_ADDRESS.values()),
        )

    def test_a_fresh_clone_renders_the_same_page(self) -> None:
        self.assertEqual(page(self.second, BLUE, False), self.page)

    def test_one_more_byte_in_a_source_changes_the_address_of_its_file(self) -> None:
        before = self.page
        for source, name in CHANGED_ADDRESS.items():
            with (self.second / source).open("a", encoding="utf-8") as file:
                file.write(" ")
            after = page(self.second, BLUE, False)
            with self.subTest(source=source):
                self.assertEqual(changed_addresses(before, after), {name})
            before = after

    def test_a_setting_changes_the_address_of_the_file_it_renders_into(self) -> None:
        for settings, name in (
            ((GREEN, False), "default.css"),
            ((BLUE, True), "iframe-handler.js"),
        ):
            with self.subTest(settings=settings):
                changed = page(self.first, *settings)
                self.assertEqual(changed_addresses(self.page, changed), {name})


if __name__ == "__main__":
    unittest.main()
