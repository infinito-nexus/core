# covers: roles/web-app-wordpress/files/shell/move_network.sh roles/web-app-wordpress/tasks/utils/move_network.yml roles/web-app-wordpress/files/mu-plugins/infinito-network-origins.php
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/move_network.sh"
FIXTURES = Path(__file__).parent / "fixtures"
WP = FIXTURES / "wp_database.php"
CONTAINER = FIXTURES / "container.sh"
OLD = "old.example.org"
ONION = "abc.onion"
CLEARNET = "example.org"
HEADS = ("blog", "biberblog", "biber.blog", "jane.user.blog", "press.example.org.blog")
DECLARED = ("biberblog.example.org", "biber.blog.example.org", "press.example.org")
MEMBERS = "user.blog.example.org"
SIBLINGS = ";".join(
    f"https://{domain},http://{head}.{ONION}"
    for domain, head in zip(
        ("blog.example.org", *DECLARED),
        ("blog", "biberblog", "biber.blog", "press"),
        strict=True,
    )
)


def _database(network: str, sites: list[str], text: str) -> dict[str, Any]:
    return {
        "network": network,
        "sites": sites,
        "text": text,
        "guid": f"https://{OLD}/?p=1",
    }


def _on_node(node: str, scheme: str) -> dict[str, Any]:
    """
    Args:
        node: the domain every site of the network lies below.
        scheme: the scheme of the addresses in the texts.

    Returns:
        What the database holds for a network on that node.
    """
    return _database(
        f"blog.{node}",
        [f"{head}.{node}" for head in HEADS],
        " ".join(f"{scheme}://{head}.{node}/a //{head}.{node}/b" for head in HEADS),
    )


@unittest.skipUnless(shutil.which("php"), "php is not installed")
class TestMoveNetwork(unittest.TestCase):
    def _move(
        self,
        database: dict[str, Any],
        base: str,
        *,
        others: tuple[str, ...] = (),
        members: str = "",
        refuses: str = "",
        warns: str = "",
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, Any]]:
        """
        Args:
            database: what the database holds before the move.
            base: the base URL the network gets.
            others: the domains of the other sites of this deploy.
            members: the domain below which members have their own sites.
            refuses: the text wp fails to replace, empty for none.
            warns: what the database answers when wp only warns, empty when wp fails.

        Returns:
            The run of the move and what the database holds afterwards.
        """
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "wp").symlink_to(WP)
            file = root / "database.json"
            file.write_text(json.dumps(database), encoding="utf-8")
            done = subprocess.run(
                [
                    "sh",
                    str(CONTAINER),
                    "wordpress",
                    "sh",
                    str(SCRIPT),
                    database["network"],
                    base,
                    "/html",
                    members,
                    *others,
                ],
                env={
                    "PATH": os.environ["PATH"],
                    "STUB_ROOT": str(root),
                    "STUB_ADDRESSES": SIBLINGS,
                    "STUB_DATABASE": str(file),
                    "STUB_REFUSES": refuses,
                    "STUB_WARNS": warns,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            held = json.loads(read_text(str(file)))
        return done, held

    def test_every_form_of_the_old_address_becomes_the_new_one(self) -> None:
        for host in ("new.example.org", "blog.old.example.org", "old.example.org.uk"):
            with self.subTest(host=host):
                before = _database(
                    OLD,
                    [OLD],
                    f"http://{OLD}/a https://{OLD}/b //{OLD}/c {OLD} "
                    rf"http:\/\/{OLD}\/d https:\/\/{OLD}\/d "
                    f"?to=http%3A%2F%2F{OLD}%2Fe ?to=https%3a%2f%2f{OLD}%2fe {OLD}.",
                )
                after = _database(
                    host,
                    [host],
                    f"https://{host}/a https://{host}/b //{host}/c {host} "
                    rf"https:\/\/{host}\/d https:\/\/{host}\/d "
                    f"?to=https%3A%2F%2F{host}%2Fe ?to=https%3a%2f%2f{host}%2fe {host}.",
                )
                done, held = self._move(before, f"https://{host}")
                self.assertEqual((0, after), (done.returncode, held), done.stderr)
                self.assertEqual(
                    after["text"],
                    self._move({**before, "text": after["text"]}, f"https://{host}")[1][
                        "text"
                    ],
                )

    def test_the_domain_of_the_network_stays_while_an_address_fails(self) -> None:
        main, child = f"blog.{ONION}", f"biberblog.{ONION}"
        for text, refuses in ((f"http://{main}/a", f"http://{main}"), ("", child)):
            with self.subTest(refuses=refuses):
                done, held = self._move(
                    _database(main, [main, child], text),
                    "https://blog.example.org",
                    others=DECLARED,
                    refuses=refuses,
                )
                self.assertNotEqual(0, done.returncode)
                self.assertEqual(main, held["network"])

    def test_a_warning_of_the_database_ends_the_move_before_the_network(self) -> None:
        main = f"blog.{ONION}"
        for child in (main, f"biberblog.{ONION}"):
            with self.subTest(child=child):
                done, held = self._move(
                    _database(main, [main, f"biberblog.{ONION}"], ""),
                    "https://blog.example.org",
                    others=DECLARED,
                    refuses=child,
                    warns="Deadlock found",
                )
                self.assertNotEqual(0, done.returncode)
                self.assertEqual(main, held["network"])

    def test_a_text_that_never_fits_does_not_hold_the_move(self) -> None:
        text = f"https://{OLD}/a"
        done, held = self._move(
            _database(OLD, [OLD], text),
            "https://new.example.org",
            refuses=text,
            warns="Data too long for column",
        )
        self.assertEqual(
            (0, _database("new.example.org", ["new.example.org"], text)),
            (done.returncode, held),
            done.stderr,
        )
        self.assertIn("Data too long", done.stdout)

    def test_the_next_deploy_finishes_a_move_that_was_cut_off(self) -> None:
        before = _on_node(ONION, "http")
        for refuses in (f"http://biberblog.{ONION}", f"//biberblog.{ONION}/b"):
            with self.subTest(refuses=refuses):
                done, held = self._move(
                    before,
                    "https://blog.example.org",
                    others=DECLARED,
                    members=MEMBERS,
                    refuses=refuses,
                )
                self.assertNotEqual(0, done.returncode)
                done, held = self._move(
                    held, "https://blog.example.org", others=DECLARED, members=MEMBERS
                )
                self.assertEqual(
                    (0, _on_node(CLEARNET, "https")),
                    (done.returncode, held),
                    done.stderr,
                )

    def test_the_next_deploy_finishes_a_move_that_lacks_only_some_domains(self) -> None:
        old, new = _on_node(ONION, "http"), _on_node(CLEARNET, "https")
        for moved in range(1, len(HEADS) + 1):
            with self.subTest(moved=moved):
                done, held = self._move(
                    {
                        **new,
                        "network": old["network"],
                        "sites": new["sites"][:moved] + old["sites"][moved:],
                    },
                    "https://blog.example.org",
                    others=DECLARED,
                    members=MEMBERS,
                )
                self.assertEqual((0, new), (done.returncode, held), done.stderr)

    def test_a_new_first_address_leaves_every_other_address_alone(self) -> None:
        others = ("biberblog.example.org", "biber.blog.example.org")
        sites = [*others, "jane.user.blog.example.org"]
        text = " ".join(
            [f"https://{site}/a {site}" for site in sites]
            + [
                "jane@blog.example.org",
                "blog.example.org@mail.example.net",
                "https://cdn.blog.example.org/b",
                "https://code.example.net/me/blog.example.org",
                "https://archive.example.net/web/*/blog.example.org",
                r"https:\/\/code.example.net\/me\/blog.example.org",
                "2026/12/blog.example.org_.png",
            ]
        )
        for base in ("news.example.org", "blog.example.net", "new.blog.example.org"):
            with self.subTest(base=base):
                done, held = self._move(
                    _database("blog.example.org", ["blog.example.org", *sites], text),
                    f"https://{base}",
                    others=others,
                    members=MEMBERS,
                )
                self.assertEqual(
                    (0, _database(base, [base, *sites], text)),
                    (done.returncode, held),
                    done.stderr,
                )

    def test_a_site_that_is_still_declared_keeps_its_address(self) -> None:
        site = "press.example.org"
        done, held = self._move(
            _database("blog.example.org", ["blog.example.org", site], site),
            "https://blog.example.net",
            others=(site, "press.example.net"),
        )
        self.assertEqual(
            (0, _database("blog.example.net", ["blog.example.net", site], site)),
            (done.returncode, held),
            done.stderr,
        )

    def test_a_declared_site_below_the_old_members_stops_the_move(self) -> None:
        site = "shop.user.example.org"
        before = _database(
            CLEARNET, [CLEARNET, "jane.user.example.org", site], f"https://{site}/a"
        )
        done, held = self._move(
            before, "https://blog.example.org", others=(site,), members=MEMBERS
        )
        self.assertNotEqual(0, done.returncode)
        self.assertIn(site, done.stderr)
        self.assertEqual(before, held)

    def test_a_site_of_another_domain_with_the_same_ending_stays(self) -> None:
        site = "shop.other.org"
        before = _database("blog.example.org", ["blog.example.org", site], site)
        done, held = self._move(
            before, "https://blog.example.net", others=("shop.other.net",)
        )
        self.assertEqual(
            (0, _database("blog.example.net", ["blog.example.net", site], site)),
            (done.returncode, held),
            done.stderr,
        )

    def test_every_site_follows_the_network_to_another_address_of_the_node(
        self,
    ) -> None:
        done, held = self._move(
            _on_node(ONION, "http"),
            "https://blog.example.org",
            others=DECLARED,
            members=MEMBERS,
        )
        self.assertEqual(
            (0, _on_node(CLEARNET, "https")), (done.returncode, held), done.stderr
        )

    def test_a_network_never_takes_the_address_of_another_site(self) -> None:
        taken = "biberblog.example.org"
        for network, sites, base, others in (
            (OLD, [OLD, taken], f"https://{taken}", (OLD,)),
            (OLD, [OLD, taken.capitalize()], f"https://{taken}", (OLD,)),
            (
                f"blog.{ONION}",
                [f"blog.{ONION}", f"biberblog.{ONION}", taken],
                "https://blog.example.org",
                (taken,),
            ),
        ):
            with self.subTest(network=network):
                before = _database(network, sites, f"https://{network}/a")
                done, held = self._move(before, base, others=others)
                self.assertNotEqual(0, done.returncode)
                self.assertIn(taken, done.stderr)
                self.assertEqual(before, held)

    def _deploy(
        self, before: dict[str, Any], declared: tuple[str, ...]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        Args:
            before: what the database holds before the deploys.
            declared: the domains of the sites, as the inventory writes them.

        Returns:
            The run of two deploys in a row and what the database holds afterwards.
        """
        move = {
            "ansible.builtin.include_role": {
                "name": "web-app-wordpress",
                "tasks_from": "utils/move_network.yml",
            }
        }
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "wp").symlink_to(WP)
            file = root / "database.json"
            file.write_text(json.dumps(before), encoding="utf-8")
            run = play_with_fake_container(
                root,
                CONTAINER,
                [
                    {
                        "block": [move, move],
                        "environment": {
                            "STUB_ADDRESSES": SIBLINGS,
                            "STUB_DATABASE": str(file),
                            "STUB_REFUSES": "",
                            "STUB_WARNS": "",
                        },
                    }
                ],
                {
                    "application_id": "web-app-wordpress",
                    "DOMAIN_PRIMARY": CLEARNET,
                    "applications": {
                        "web-app-wordpress": {"domains": {"canonical": list(declared)}}
                    },
                    "TLS_ENABLED": True,
                    "TLS_MODE": "self_signed",
                    "WORDPRESS_CONTAINER_ADDRESS": "wordpress",
                    "WORDPRESS_DOCKER_HTML_PATH": "/html",
                    "WORDPRESS_SITE_DOMAINS": list(declared),
                    "WORDPRESS_SITE_OWNER_ENABLED": True,
                    "WORDPRESS_SITE_OWNER_PARENT_DOMAIN": MEMBERS,
                    "WORDPRESS_URL": f"https://{declared[0]}/",
                    "WORDPRESS_USER": "www-data",
                },
            )
            held = json.loads(read_text(str(file)))
        return run, held

    @unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
    def test_a_deploy_moves_every_site_it_declares(self) -> None:
        run, held = self._deploy(
            _on_node(ONION, "http"), ("blog.example.org", *DECLARED)
        )
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(_on_node(CLEARNET, "https"), held)

    @unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
    def test_sites_with_capital_letters_in_the_inventory_follow_too(self) -> None:
        run, held = self._deploy(
            _on_node(ONION, "http"),
            ("Blog.example.org", *(domain.capitalize() for domain in DECLARED)),
        )
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(_on_node(CLEARNET, "https"), held)


if __name__ == "__main__":
    unittest.main()
