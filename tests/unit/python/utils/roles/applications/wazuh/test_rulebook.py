# covers: utils/roles/applications/wazuh/rulebook.py utils/roles/applications/wazuh/content.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import dump_yaml
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.monitoring import WATCHER
from utils.roles.applications.wazuh.rulebook import (
    CATEGORIES,
    HEADINGS,
    engine_errors,
    owasp_errors,
    power_errors,
    ruleset_errors,
)
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

LIMITS = {"monitors": 4, "shared_rules": 3, "rules": 1}
SHARES = {"shared": 2, "social": 1}
CHAT = "web-app-chat"
TITLE = "{{ service.name }}: Something happened"
LINE = {
    "name": "a line",
    "fields": {
        "service.name": CHAT,
        "event.action": "x",
        "url.path": "/api/x",
        "source.address": "203.0.113.7",
        "docker.Action": "die",
    },
}
PAGE = "# Page\n\n" + "\n".join(
    f"## {heading}\n\n1. One.\n2. Two.\n3. Three.\n" for heading in HEADINGS
)


class RolesCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles = Path(tmp.name)
        self.write(WATCHER, "integration.yml", self.integration("shared"))

    @staticmethod
    def integration(title: str) -> dict:
        return {"title": title, "category": "applications", "description": title}

    def write(self, role: str, name: str, content: object) -> Path:
        path = self.roles / role / FOLDER / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            path.write_text(content)
        else:
            dump_yaml(path, content)
        _reset_cache_for_tests()
        return path

    def rule(self, role: str, name: str, page: str = PAGE, **changes: object) -> None:
        """
        Args:
            role: the role that brings the rule.
            name: its file name without the suffix.
            page: what its page holds, empty for no page.
            changes: ``title``, ``level`` or the ``field`` it reads.
        """
        title = changes.get("title", TITLE)
        field = changes.get("field", "event.action")
        body = {
            "metadata": {"title": title},
            "level": changes.get("level", "medium"),
            "detection": {"condition": "one", "one": {field: "x"}},
        }
        self.write(role, f"rules/{name}.yml", body)
        near = {"name": "another line", "fields": {field: "y"}}
        self.write(role, "samples.yml", [{**LINE, "rules": [title]}, near])
        if page:
            self.write(role, f"runbooks/{name}.md", page)

    def monitor(self, role: str, *names: str, **changes: object) -> None:
        entries = []
        for name in names:
            entry = {
                "name": name,
                "title": name,
                "severity": "high",
                "count": 2,
                "minutes": 1,
                "where": {"event.action": "x"},
                "per": ["service.name"],
            }
            entries.append({**entry, **changes})
            self.write(role, f"runbooks/{name}.md", PAGE)
        self.write(role, "monitors.yml", entries)
        if not (self.roles / role / FOLDER / "samples.yml").is_file():
            self.write(role, "samples.yml", [LINE])

    def errors(self) -> list[str]:
        return ruleset_errors(self.roles, LIMITS, SHARES)


class TestTheRulesOfTheRoles(RolesCase):
    def assert_one(self, *parts: str) -> None:
        (error,) = self.errors()
        for part in parts:
            self.assertIn(part, error)

    def test_a_rule_with_title_sample_and_page_is_fine(self) -> None:
        self.rule(CHAT, "one")
        self.monitor(CHAT, "many")
        self.assertEqual([], self.errors())

    def test_rules_with_a_folder_have_their_pages_in_the_same_folder(self) -> None:
        self.rule(CHAT, "room/one")
        self.assertEqual([], self.errors())
        (self.roles / CHAT / FOLDER / "runbooks/room/one.md").unlink()
        self.assert_one(f"{CHAT}/room/one", "has no page runbooks/room/one.md")
        self.write(CHAT, "runbooks/one.md", PAGE)
        self.assertEqual(2, len(self.errors()))

    def test_a_title_names_the_application_and_the_event(self) -> None:
        for title, message in (
            ("Something happened", "does not begin with"),
            ("{{ service.name }}: ", "names no event"),
        ):
            with self.subTest(title=title):
                self.rule(CHAT, "one", title=title)
                self.assert_one(f"{CHAT}/one", message)

    def test_a_rule_from_medium_up_needs_a_page(self) -> None:
        for level in ("medium", "high", "critical"):
            with self.subTest(level=level):
                self.rule(CHAT, "one", page="", level=level)
                self.assert_one(f"{CHAT}/one", "has no page runbooks/one.md")
        self.rule(CHAT, "one", page="", level="low", title="Something")
        self.assertEqual([], self.errors())

    def test_a_monitor_needs_a_page_and_counts_per_application(self) -> None:
        self.monitor(CHAT, "many", per=["source.address", "service.name"])
        self.assert_one(f"{CHAT}/many", "service.name")
        self.monitor(CHAT, "many")
        (self.roles / CHAT / FOLDER / "runbooks/many.md").unlink()
        self.assert_one(f"{CHAT}/many", "has no page")

    def test_a_page_answers_the_five_questions(self) -> None:
        for page, message in (
            (PAGE.replace("## Three checks", "## Checks"), "has the headings"),
            (PAGE.replace("3. Three.\n", ""), "holds 2 numbered steps"),
            (f"# Page\n\n## {HEADINGS[0]}\n" + PAGE.split("3. Three.", 1)[1], "empty"),
        ):
            with self.subTest(message=message):
                self.rule(CHAT, "one", page=page)
                self.assert_one("one.md", message)

    def test_a_page_belongs_to_a_rule(self) -> None:
        self.rule(CHAT, "one")
        self.write(CHAT, "runbooks/gone.md", PAGE)
        self.assert_one("runbooks/gone.md", "belongs to no rule")

    def test_a_rule_reads_no_field_of_the_container_engine(self) -> None:
        self.rule(CHAT, "one", field="docker.Actor.Attributes.name")
        self.assert_one(f"{CHAT}/one", "docker.*")
        self.rule(CHAT, "one")
        self.monitor(CHAT, "many", where={"docker.Action": "die"})
        self.assert_one(f"{CHAT}/many", "docker.*")

    def test_a_rule_is_proven_by_a_line(self) -> None:
        self.rule(CHAT, "one")
        near = {"name": "another line", "fields": {"event.action": "y"}}
        self.write(CHAT, "samples.yml", [near])
        self.assert_one(f"{CHAT}/one", "is found by no line of samples.yml")

    def test_a_rule_reads_a_line_it_must_not_find(self) -> None:
        found = {**LINE, "rules": [TITLE]}
        for fields, fine in (
            ({"event.action": "y"}, True),
            ({"service.name": CHAT}, False),
            ({"url.path": "/api/y"}, False),
        ):
            with self.subTest(fields=fields):
                self.rule(CHAT, "one")
                near = {"name": "another line", "fields": fields}
                self.write(CHAT, "samples.yml", [found, near])
                if fine:
                    self.assertEqual([], self.errors())
                else:
                    self.assert_one(f"{CHAT}/one", "must not find")

    def test_the_content_names_nothing_only_docker_writes(self) -> None:
        self.rule(CHAT, "one")
        self.assertEqual([], engine_errors(self.roles))
        for name in ("com.docker.compose.project", "dockerd[1]", "/var/lib/docker/x"):
            with self.subTest(name=name):
                self.write(CHAT, "decoders/one.yml", {"check": name})
                (error,) = engine_errors(self.roles)
                self.assertIn(f"{CHAT}/{FOLDER}/decoders/one.yml", error)

    def test_a_monitor_counts_a_line_of_the_samples(self) -> None:
        for where, per, fine in (
            ({"event.action": ["w", "x"], "url.path|startswith": "/api/"}, [], True),
            ({"event.action": "typo"}, [], False),
            ({"event.actoin": "x"}, [], False),
            ({"url.path|startswith": "/login"}, [], False),
            ({"event.action": "x"}, ["source.adress"], False),
        ):
            with self.subTest(where=where, per=per):
                self.monitor(CHAT, "many", where=where, per=["service.name", *per])
                expected = [] if fine else [f"{CHAT}/many counts no line"]
                found = [error.partition(" of samples")[0] for error in self.errors()]
                self.assertEqual(expected, found)

    def test_a_level_nobody_knows_is_named(self) -> None:
        self.rule(CHAT, "one", level="hgih", page="")
        self.assert_one(f"{CHAT}/one", "hgih")

    def test_two_roles_do_not_share_a_title(self) -> None:
        self.rule(CHAT, "one")
        self.rule("web-app-mail", "one")
        self.assert_one("Something happened", "exists twice")

    def test_a_rule_and_a_monitor_do_not_share_a_page(self) -> None:
        self.rule(CHAT, "one")
        self.monitor(CHAT, "one")
        self.assert_one(f"{CHAT}/one", "exists twice")


class TestWhatTheManagerHolds(RolesCase):
    def test_the_shared_integration_holds_more_rules_than_another_one(self) -> None:
        self.write("web-app-mail", "integration.yml", self.integration("social"))
        for number, role in enumerate((CHAT, "web-app-blog", "web-app-mail")):
            self.rule(role, "one", title=f"{TITLE} {number}")
        self.assertEqual([], self.errors())
        self.rule(WATCHER, "one", title=f"{TITLE} here")
        self.assertEqual([], self.errors())
        self.rule("web-app-shop", "one", title=f"{TITLE} there")
        self.assertEqual(["shared has 4 rules, 3 are allowed"], self.errors())

    def test_an_integration_keeps_to_its_share_of_the_monitors(self) -> None:
        self.write(CHAT, "integration.yml", self.integration("social"))
        self.monitor(CHAT, "one", "two")
        self.assertEqual(["social has 2 monitors, 1 are allowed"], self.errors())
        self.write(CHAT, "integration.yml", self.integration("nobody"))
        self.assertEqual(["nobody has 2 monitors, 0 are allowed"], self.errors())

    def test_the_shares_fit_into_the_manager(self) -> None:
        (error,) = ruleset_errors(self.roles, LIMITS, {"shared": 3, "social": 2})
        self.assertIn("add up to 5 monitors", error)


class TestTheCategoriesOfOwasp(RolesCase):
    def errors_of(self, **changes: object) -> list[str]:
        table = {key: {"reason": "no line shows it"} for key in CATEGORIES}
        self.write(WATCHER, "owasp.yml", {**table, **changes})
        return owasp_errors(self.roles)

    def test_a_rule_a_monitor_or_a_reason_is_enough(self) -> None:
        self.rule(CHAT, "one")
        self.monitor(CHAT, "many")
        self.assertEqual([], self.errors_of(A05={"seen_by": {CHAT: ["one", "many"]}}))

    def test_a_gap_is_named(self) -> None:
        for entry, message in (
            ({}, "A05 needs either"),
            ({"seen_by": {CHAT: []}}, "A05 needs either"),
            ({"seen_by": {CHAT: ["gone"]}}, f"{CHAT}/gone, which does not exist"),
        ):
            with self.subTest(entry=entry):
                (error,) = self.errors_of(A05=entry)
                self.assertIn(message, error)
        self.assertEqual(["A11 is no category"], self.errors_of(A11={}))


class TestTheRightsOfTheContainers(RolesCase):
    forms = (
        (ROLE_FILE_TEMPL_COMPOSE, "    privileged: true\n", "privileged"),
        ("files/python/script.py", 'run("--privileged")\n', "privileged"),
        (ROLE_FILE_TEMPL_COMPOSE, '    network_mode: "host"\n', "host-network"),
        (ROLE_FILE_TEMPL_COMPOSE, "  net:\n    name: host\n", "host-network"),
        ("files/python/script.py", '["--network", "host"]\n', "host-network"),
        (
            ROLE_FILE_TEMPL_COMPOSE,
            "- /var/run/docker.sock:/var/run/docker.sock\n",
            "container-socket",
        ),
        (
            ROLE_FILE_META_VOLUMES,
            "docker:\n  source: /var/run/docker.sock\n",
            "container-socket",
        ),
        (ROLE_FILE_META_VOLUMES, 'all:\n  source: "/"\n', "container-socket"),
        ("tasks/run.yml", "- /var/run:/var/run:ro\n", "container-socket"),
        (ROLE_FILE_TEMPL_COMPOSE, "    pid: host\n", "host-processes"),
        ("tasks/run.yml", "- --pid\n- host\n", "host-processes"),
        (ROLE_FILE_TEMPL_COMPOSE, "      - SYS_ADMIN\n", "host-admin"),
        ("tasks/run.yml", "run --cap-add=ALL x\n", "host-admin"),
        ("tasks/run.yml", "+ ['--network', 'host']\n", "host-network"),
        ("tasks/run.yml", "argv:\n  - --network\n  - host\n", "host-network"),
        (ROLE_FILE_VARS_MAIN, "FLAGS: --network=host\n", "host-network"),
    )

    def put(self, name: str, text: str) -> None:
        path = self.roles / CHAT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        _reset_cache_for_tests()

    def test_every_way_to_give_a_right_has_to_be_declared(self) -> None:
        for name, text, power in self.forms:
            with self.subTest(text=text):
                self.put(name, text)
                (error,) = power_errors(self.roles, {})
                self.assertIn(f"{CHAT} has {power}", error)
                self.assertEqual([], power_errors(self.roles, {CHAT: [power]}))
                (self.roles / CHAT / name).unlink()

    def test_a_right_no_container_has_any_more_is_named(self) -> None:
        self.put(ROLE_FILE_TEMPL_COMPOSE, "    privileged: false\n")
        (error,) = power_errors(self.roles, {CHAT: ["privileged"]})
        self.assertIn(f"{CHAT} is declared to have privileged", error)

    def test_other_uses_of_the_words_are_no_right(self) -> None:
        for name, text in (
            (ROLE_FILE_META_SERVICES, "a:\n  unprivileged: true\n"),
            ("templates/daemon.json.j2", '{"args": ["--network=host"]}'),
            ("templates/nginx.conf.j2", 'connect("unix:/var/run/docker.sock")'),
            (ROLE_FILE_TEMPL_COMPOSE, "  hostname: host-1\n"),
        ):
            with self.subTest(name=name):
                self.put(name, text)
                self.assertEqual([], power_errors(self.roles, {}))


if __name__ == "__main__":
    unittest.main()
