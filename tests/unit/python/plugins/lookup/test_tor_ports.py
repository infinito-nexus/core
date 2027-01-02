# covers: ansible.cfg meta/categories.yml meta/distros.yml plugins/lookup/** roles/svc-db-openldap/meta/volumes.yml roles/svc-db-openldap/vars/main.yml roles/web-app-gitea/meta/volumes.yml roles/web-app-gitea/vars/main.yml roles/web-app-hugo/meta/** roles/web-app-hugo/vars/main.yml roles/web-svc-coturn/meta/volumes.yml roles/web-svc-coturn/vars/main.yml
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from ansible.errors import AnsibleError

from plugins.lookup import tor_ports
from plugins.lookup.tor_ports import (
    LookupModule,
    collect_exposed_ports,
    collect_onion_ports,
)
from tests.utils.recording_applications import RecordingApplications
from utils.cache.reset import _reset_cache_for_tests
from utils.cache.yaml import dump_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES


def _write_services(roles_dir: Path, role: str, payload: dict) -> None:
    payload = dict(payload)
    payload.setdefault("tor", {"enabled": True})
    path = roles_dir / role / ROLE_FILE_META_SERVICES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_yaml_str(payload), encoding="utf-8")


class TestTorPortsLookup(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.roles_dir = Path(self._tmpdir.name) / "roles"
        self.roles_dir.mkdir(parents=True)
        _reset_cache_for_tests()
        _write_services(
            self.roles_dir,
            "web-app-gitea",
            {
                "gitea": {
                    "ports": {
                        "public": {"ssh": 2201},
                        "local": {"http": 8002},
                        "onion": {"ssh": True},
                    }
                }
            },
        )
        _write_services(
            self.roles_dir,
            "svc-db-openldap",
            {"openldap": {"ports": {"public": {"ldaps": 636}, "local": {"ldap": 389}}}},
        )
        _write_services(
            self.roles_dir,
            "web-svc-coturn",
            {
                "coturn": {
                    "ports": {
                        "public": {
                            "stun_turn": 3481,
                            "stun_turn_tls": 5351,
                            "relay": {"start": 20000, "end": 39999},
                        },
                        "local": {"http": 8064},
                    }
                }
            },
        )
        _write_services(
            self.roles_dir,
            "web-app-hugo",
            {"hugo": {"ports": {"local": {"http": 8008}}}},
        )
        self.lookup = LookupModule()
        self.lookup._templar = None

    def tearDown(self) -> None:
        _reset_cache_for_tests()
        self._tmpdir.cleanup()

    @staticmethod
    def _apps(**roles: dict) -> dict:
        """The variant-merged applications view for the given roles.

        Every entity keeps its own ``ports``; the top-level ``tor:`` block of
        ``meta/services.yml`` merges in as one more entity alongside them.
        """
        return {role: {"services": dict(entities)} for role, entities in roles.items()}

    def test_only_named_categories_are_forwarded_sorted(self) -> None:
        apps = self._apps(
            **{
                "web-app-gitea": {
                    "gitea": {
                        "ports": {"public": {"ssh": 2201}, "onion": {"ssh": True}}
                    }
                },
                "web-app-mailu": {
                    "mailu": {
                        "ports": {
                            "public": {"smtp": 25, "smtps": 465, "imap": 143},
                            "onion": {"smtp": True},
                        }
                    }
                },
            }
        )

        ports = collect_onion_ports(apps, ["web-app-gitea", "web-app-mailu"])

        self.assertEqual(ports, [25, 2201])

    def test_local_wins_over_public_for_the_same_category(self) -> None:
        """``container_ports`` publishes the local port when the category has
        one, so the forward must target that and not the public alias."""
        apps = self._apps(
            **{
                "web-app-x": {
                    "x": {
                        "ports": {
                            "local": {"http": 8080},
                            "public": {"http": 80},
                            "onion": {"http": True},
                        }
                    }
                }
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-x"]), [8080])

    def test_a_falsy_or_unrendered_flag_forwards_nothing(self) -> None:
        """The input must be the rendered view: template text left in the flag
        is not quietly read as enabled."""
        apps = self._apps(
            **{
                "web-app-a": {
                    "a": {"ports": {"public": {"ssh": 22}, "onion": {"ssh": False}}}
                },
                "web-app-b": {
                    "b": {
                        "ports": {
                            "public": {"ssh": 23},
                            "onion": {"ssh": "{{ 'svc-net-tor' in group_names }}"},
                        }
                    }
                },
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-a", "web-app-b"]), [])

    def test_udp_only_categories_are_never_forwarded(self) -> None:
        apps = self._apps(
            **{
                "web-svc-coturn": {
                    "coturn": {
                        "ports": {
                            "public": {
                                "media": 10000,
                                "stun_turn": 3481,
                                "stun_turn_tls": 5351,
                                "ssh": 2299,
                                "relay": {"start": 20000, "end": 39999},
                            },
                            "onion": {
                                "media": True,
                                "relay": True,
                                "stun_turn": True,
                                "stun_turn_tls": True,
                                "ssh": True,
                            },
                        }
                    }
                }
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-svc-coturn"]), [2299])

    def test_a_category_with_no_declared_port_is_skipped(self) -> None:
        apps = self._apps(
            **{
                "web-app-x": {
                    "x": {"ports": {"public": {"ssh": 2201}, "onion": {"typo": True}}}
                }
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-x"]), [])

    def test_a_role_without_an_onion_block_forwards_nothing(self) -> None:
        apps = self._apps(
            **{"web-app-hugo": {"hugo": {"ports": {"local": {"http": 8008}}}}}
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-hugo"]), [])

    def test_the_port_flag_is_the_gate_not_the_tor_flag(self) -> None:
        """``services.tor.enabled`` is the dependency edge onto svc-net-tor, not
        the port forward; ``ports.onion`` alone decides what gets a
        HiddenServicePort."""
        apps = self._apps(
            **{
                "web-app-gitea": {
                    "tor": {"enabled": False},
                    "gitea": {
                        "ports": {"public": {"ssh": 2201}, "onion": {"ssh": True}}
                    },
                }
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-gitea"]), [2201])

    def test_role_outside_the_deploy_is_ignored(self) -> None:
        apps = self._apps(
            **{
                "web-app-gitea": {
                    "gitea": {
                        "ports": {"public": {"ssh": 2201}, "onion": {"ssh": True}}
                    }
                }
            }
        )

        self.assertEqual(collect_onion_ports(apps, ["web-app-nope"]), [])

    def _mail_apps(self) -> dict:
        """Stalwart provides email; Mailu only covers it, as the migration round
        deploys both."""
        return self._apps(
            **{
                "web-app-stalwart": {
                    "stalwart": {
                        "provides": "email",
                        "ports": {
                            "public": {"smtp": 25, "imaps": 993},
                            "onion": {"smtp": True},
                        },
                    }
                },
                "web-app-mailu": {
                    "mailu": {
                        "covers": ["email"],
                        "ports": {
                            "public": {"smtp": 25, "submission": 587, "imap": 143},
                            "onion": {"smtp": True, "submission": True, "imap": True},
                        },
                    }
                },
            }
        )

    def test_a_coverer_keeps_its_ports_when_it_is_the_only_provider(self) -> None:
        ports = collect_onion_ports(self._mail_apps(), ["web-app-mailu"])

        self.assertEqual(ports, [25, 143, 587])

    def test_a_coverer_is_skipped_when_another_deployed_role_provides(self) -> None:
        """The provider owns the host mail ports, so the co-tenant's forwards
        would advertise endpoints nothing answers on."""
        ports = collect_onion_ports(
            self._mail_apps(), ["web-app-stalwart", "web-app-mailu"]
        )

        self.assertEqual(ports, [25])

    def test_the_provider_keeps_its_own_ports_beside_a_coverer(self) -> None:
        both = collect_onion_ports(
            self._mail_apps(), ["web-app-stalwart", "web-app-mailu"]
        )

        self.assertEqual(
            both, collect_onion_ports(self._mail_apps(), ["web-app-stalwart"])
        )

    def _wrapped_mail_apps(self, provider: str) -> dict:
        return self._apps(
            **{
                "web-app-email": {"email": {"provider": provider}},
                "web-app-stalwart": {
                    "stalwart": {
                        "covers": ["email"],
                        "ports": {
                            "public": {"smtp": 25, "imaps": 993},
                            "onion": {"smtp": True},
                        },
                    }
                },
                "web-app-mailu": {
                    "mailu": {
                        "covers": ["email"],
                        "ports": {
                            "public": {"smtp": 25, "submission": 587, "imap": 143},
                            "onion": {"smtp": True, "submission": True, "imap": True},
                        },
                    }
                },
            }
        )

    def test_the_wrapper_default_forwards_only_its_provider(self) -> None:
        ports = collect_onion_ports(
            self._wrapped_mail_apps("web-app-stalwart"),
            ["web-app-email", "web-app-stalwart", "web-app-mailu"],
        )

        self.assertEqual(ports, [25])

    def test_a_wrapper_override_forwards_the_selected_provider(self) -> None:
        ports = collect_onion_ports(
            self._wrapped_mail_apps("web-app-mailu"),
            ["web-app-email", "web-app-stalwart", "web-app-mailu"],
        )

        self.assertEqual(ports, [25, 143, 587])

    def test_an_undeployed_selection_silences_no_provider(self) -> None:
        ports = collect_onion_ports(
            self._wrapped_mail_apps("web-app-mailu"),
            ["web-app-email", "web-app-stalwart"],
        )

        self.assertEqual(ports, [25])

    def test_collect_onion_ports_ignores_non_mappings(self) -> None:
        self.assertEqual(collect_onion_ports({}, ["a"]), [])
        self.assertEqual(collect_onion_ports(None, ["a"]), [])
        apps = {"a": {"services": {"s": {"ports": {"onion": True}}}}}
        self.assertEqual(collect_onion_ports(apps, ["a"]), [])

    def test_collect_exposed_ports_gated_and_deployed(self) -> None:
        apps = {
            "svc-db-postgres": {
                "services": {
                    "postgres": {
                        "exposed": True,
                        "ports": {"local": {"postgres": 5432}},
                    }
                }
            },
            "svc-db-mariadb": {
                "services": {
                    "mariadb": {"exposed": False, "ports": {"local": {"mariadb": 3306}}}
                }
            },
            "svc-db-openldap": {
                "services": {
                    "openldap": {
                        "exposed": True,
                        "ports": {"local": {"ldap": 389}, "public": {"ldaps": 636}},
                    }
                }
            },
            "web-app-x": {
                "services": {
                    "x": {"exposed": True, "ports": {"public": {"http": 8080}}}
                }
            },
        }
        ports = collect_exposed_ports(
            apps, ["svc-db-postgres", "svc-db-openldap", "svc-db-mariadb"]
        )
        self.assertEqual(ports, [389, 5432])

    def test_collect_exposed_ports_ignores_non_mappings(self) -> None:
        self.assertEqual(collect_exposed_ports({}, ["a"]), [])
        self.assertEqual(collect_exposed_ports(None, ["a"]), [])
        apps = {"a": {"services": {"s": {"exposed": True, "ports": None}}}}
        self.assertEqual(collect_exposed_ports(apps, ["a"]), [])

    def test_run_returns_hidden_service_mappings(self) -> None:
        result = self.lookup.run(
            [],
            variables={"group_names": ["web-app-gitea", "web-app-hugo"]},
            roles_dir=str(self.roles_dir),
        )[0]
        self.assertEqual(result, [{"onion_port": 2201, "target": "127.0.0.1:2201"}])

    def test_run_forwards_nothing_without_an_onion_opt_in(self) -> None:
        result = self.lookup.run(
            [],
            variables={"group_names": ["svc-db-openldap", "web-svc-coturn"]},
            roles_dir=str(self.roles_dir),
        )[0]
        self.assertEqual(result, [])

    def _run_on(self, applications: RecordingApplications, **kwargs) -> list:
        loader = mock.MagicMock()
        loader.get.return_value.run.return_value = [applications]
        with mock.patch.object(tor_ports, "lookup_loader", loader):
            return self.lookup.run(
                [], variables={"group_names": ["web-app-gitea"]}, **kwargs
            )[0]

    def test_only_the_deployed_applications_are_read(self) -> None:
        for host_mode in (False, True):
            applications = RecordingApplications(
                self._apps(
                    **{
                        "web-app-gitea": {
                            "gitea": {
                                "ports": {
                                    "local": {"ssh": 2201},
                                    "onion": {"ssh": True},
                                }
                            }
                        },
                        "web-app-hugo": {"hugo": {"ports": {"local": {"ssh": 2202}}}},
                    }
                )
            )
            with self.subTest(host_mode=host_mode):
                self._run_on(applications, host_mode=host_mode)
                self.assertEqual({"web-app-gitea"}, set(applications.read))

    def test_a_failing_render_forwards_nothing_outside_host_mode(self) -> None:
        applications = RecordingApplications(
            {"web-app-gitea": AnsibleError("a variable of the render")}
        )
        self.assertEqual([], self._run_on(applications))
        with self.assertRaisesRegex(AnsibleError, "of the render"):
            self._run_on(applications, host_mode=True)

    def test_empty_group_names(self) -> None:
        result = self.lookup.run([], variables={}, roles_dir=str(self.roles_dir))[0]
        self.assertEqual(result, [])

    def test_terms_raise(self) -> None:
        with self.assertRaises(AnsibleError):
            self.lookup.run(["x"], variables={})


if __name__ == "__main__":
    unittest.main()
