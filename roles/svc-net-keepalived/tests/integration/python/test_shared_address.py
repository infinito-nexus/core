# covers: roles/svc-net-keepalived/** roles/sys-sysctl/** roles/sys-svc-proxy/templates/headers/forwarded_base.conf.j2 tasks/stages/01_constructor.yml tasks/stages/03_destructor.yml tasks/utils/load/handlers.yml roles/svc-prx-openresty/handlers/** utils/roles/invocations.py plugins/action/stack_host_template.py plugins/action/uri_retry.py
from __future__ import annotations

import re
import shutil
import signal
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from ._lab import FRONT_PROXY, VISITOR, Lab, Server, missing_tools

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable

_CHANGED = re.compile(r"\bchanged=(\d+)\b")

FORGED = "203.0.113.9"
ADDRESS_HEADERS = (
    "Forwarded",
    "X-Forwarded",
    "X-Forwarded-For",
    "Forwarded-For",
    "X-Original-Forwarded-For",
    "X-Vercel-Forwarded-For",
    "X-Real-IP",
    "Client-IP",
    "X-Client-IP",
    "X-Cluster-Client-IP",
    "True-Client-IP",
    "Proxy-Client-IP",
    "WL-Proxy-Client-IP",
    "X-Remote-IP",
    "X-Remote-Addr",
    "Remote-Addr",
    "X-Originating-IP",
    "X-ProxyUser-IP",
    "X-Envoy-External-Address",
    "CF-Connecting-IP",
    "CF-Connecting-IPv6",
    "CF-Pseudo-IPv4",
    "Fastly-Client-IP",
    "Fly-Client-IP",
    "X-Azure-ClientIP",
    "X-Azure-SocketIP",
    "X-Appengine-User-IP",
)


class _LabCase(unittest.TestCase):
    """
    Args:
        servers: how many servers share the address.
        trusted_proxies: the addresses whose word about the visitor counts.
    """

    servers: int
    trusted_proxies: tuple[str, ...]
    lab: Lab

    @classmethod
    def setUpClass(cls) -> None:
        reason = missing_tools()
        if reason:
            raise unittest.SkipTest(reason)
        work = tempfile.TemporaryDirectory(prefix="keepalived-")
        cls.addClassCleanup(work.cleanup)
        cls.lab = cls.enterClassContext(
            Lab(Path(work.name), cls.servers, list(cls.trusted_proxies))
        )
        for server in cls.lab.servers:
            result = cls.lab.deploy_in_turn(server)
            if result.returncode != 0:
                raise AssertionError(result.stdout + result.stderr)

    def _changes(self, result: subprocess.CompletedProcess[str]) -> int:
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return int(_CHANGED.search(result.stdout).group(1))

    def _fails_with_a_broken_proxy(
        self, play: Callable[[], subprocess.CompletedProcess[str]]
    ) -> None:
        """
        Args:
            play: runs a deploy or a removal on the first server.
        """
        broken = self.lab.servers[0].root / "global" / "broken.conf"
        broken.write_text("broken;\n")
        try:
            self.assertNotEqual(play().returncode, 0)
        finally:
            broken.unlink()


class TestTwoServers(_LabCase):
    servers = 2
    trusted_proxies = ()

    def _holder_and_other(self) -> tuple[Server, Server]:
        (holder,) = self.lab.holders()
        (other,) = [s for s in self.lab.servers if s is not holder]
        return holder, other

    def _moves(self, stop, bring_back, limit: float) -> None:
        """
        Args:
            stop: takes the holding server out.
            bring_back: repairs it.
            limit: seconds within which the other server must answer.
        """
        holder, other = self._holder_and_other()
        self.lab.visit([holder], 10)
        stopper = threading.Thread(target=stop, args=(holder,))
        stopped = time.monotonic()
        stopper.start()
        try:
            answered, _ = self.lab.visit([other], 30)
        finally:
            stopper.join()
            bring_back(holder)
        self.assertLess(answered - stopped, limit)
        self.assertEqual(self.lab.settle(8), [other])

    def test_the_other_server_answers_when_the_holder_loses_power(self) -> None:
        self._moves(
            lambda server: server.power_off(), lambda server: server.power_on(), 6
        )

    def test_the_other_server_answers_when_the_cable_is_pulled(self) -> None:
        self._moves(
            lambda server: server.cable("down"), lambda server: server.cable("up"), 6
        )

    def test_the_other_server_answers_when_keepalived_is_stopped(self) -> None:
        self._moves(
            lambda server: server.systemctl("stop"),
            lambda server: server.systemctl("start"),
            2,
        )

    def test_a_holder_whose_proxy_hangs_gets_no_traffic(self) -> None:
        self._moves(
            lambda server: server.signal_proxy(signal.SIGSTOP),
            lambda server: server.signal_proxy(signal.SIGCONT),
            10,
        )

    def test_a_server_that_starts_with_a_broken_proxy_leaves_a_free_address(
        self,
    ) -> None:
        holder, other = self._holder_and_other()
        other.systemctl("stop")
        holder.systemctl("stop")
        other.signal_proxy(signal.SIGSTOP)
        other.systemctl("start")
        try:
            self.assertEqual(self.lab.ever_held(10), set())
            other.signal_proxy(signal.SIGCONT)
            self.assertEqual(self.lab.settle(8), [other])
        finally:
            other.signal_proxy(signal.SIGCONT)
            holder.systemctl("start")

    def test_a_server_does_not_deploy_while_another_one_holds_the_address(
        self,
    ) -> None:
        holder, other = self._holder_and_other()

        for whitelist in ([], ["web-app-other"]):
            with self.subTest(whitelist=whitelist):
                self.lab.whitelist = whitelist
                self.addCleanup(self.lab.whitelist.clear)
                self.assertNotEqual(self.lab.deploy(other, True).returncode, 0)
                self.assertEqual(self.lab.holders(), [holder])

    def test_a_deploy_ends_with_an_error_when_the_address_has_moved(self) -> None:
        holder, other = self._holder_and_other()

        self._changes(self.lab.run_last_stage(holder, ["svc-net-keepalived"]))
        lost = self.lab.run_last_stage(other, ["svc-net-keepalived"])
        self.assertNotEqual(lost.returncode, 0)

    def test_a_deploy_ends_well_when_the_address_is_free_for_a_moment(self) -> None:
        holder, other = self._holder_and_other()
        other.systemctl("stop")
        holder.signal_proxy(signal.SIGSTOP)
        healing = threading.Timer(8, holder.signal_proxy, (signal.SIGCONT,))
        try:
            self.assertEqual(self.lab.settle(10), [])
            healing.start()
            self._changes(self.lab.run_last_stage(holder, ["svc-net-keepalived"]))
        finally:
            healing.cancel()
            holder.signal_proxy(signal.SIGCONT)
            other.systemctl("start")

    def test_a_service_can_bind_the_address_on_a_waiting_server(self) -> None:
        _, other = self._holder_and_other()

        self.assertFalse(other.holds_shared())
        self.assertTrue(other.can_bind_shared())

    def test_a_foreign_vrrp_message_does_not_take_the_address(self) -> None:
        preferred, holder = self.lab.servers
        preferred.systemctl("stop")
        self.lab.visit([holder], 10)
        preferred.systemctl("start")
        for source, ttl in ((VISITOR, 255), (preferred.address, 254)):
            with self.subTest(source=source, ttl=ttl):
                self.lab.advertise(source, ttl, 6)
                self.assertEqual(self.lab.holders(), [holder])

    def test_a_second_deploy_changes_nothing(self) -> None:
        holder, other = self._holder_and_other()

        self.assertEqual(self._changes(self.lab.deploy(holder, True)), 0)
        self.assertEqual(self.lab.holders(), [holder])
        self.assertEqual(self._changes(self.lab.deploy_in_turn(other)), 0)


class TestThreeServers(_LabCase):
    servers = 3
    trusted_proxies = ()

    def test_the_last_healthy_server_answers_when_two_are_gone(self) -> None:
        (first,) = self.lab.holders()
        others = [server for server in self.lab.servers if server is not first]
        first.power_off()
        try:
            _, name = self.lab.visit(others, 30)
            (second,) = [server for server in others if server.name == name]
            (third,) = [server for server in others if server is not second]
            second.signal_proxy(signal.SIGSTOP)
            try:
                self.lab.visit([third], 30)
            finally:
                second.signal_proxy(signal.SIGCONT)
        finally:
            first.power_on()
        self.assertEqual(self.lab.settle(8), [third])


class TestTrustedProxies(_LabCase):
    servers = 1
    trusted_proxies = (FRONT_PROXY,)

    def test_a_forged_address_header_from_outside_does_not_reach_the_app(self) -> None:
        received = self.lab.ask(VISITOR, dict.fromkeys(ADDRESS_HEADERS, FORGED))

        self.assertEqual(
            {
                name: received[name.lower()]
                for name in ADDRESS_HEADERS
                if name.lower() in received
            },
            {"X-Forwarded-For": VISITOR, "X-Real-IP": VISITOR},
        )
        self.assertNotIn(FORGED, received.values())

    def test_a_trusted_proxy_names_the_visitor(self) -> None:
        received = self.lab.ask(FRONT_PROXY, {"X-Forwarded-For": VISITOR})

        self.assertEqual(received["x-forwarded-for"], VISITOR)
        self.assertEqual(received["x-real-ip"], VISITOR)

    def test_a_visitor_cannot_forge_through_a_trusted_proxy(self) -> None:
        received = self.lab.ask(
            FRONT_PROXY, {"X-Forwarded-For": f"{FORGED}, {VISITOR}"}
        )

        self.assertEqual(received["x-forwarded-for"], VISITOR)
        self.assertEqual(received["x-real-ip"], VISITOR)


class TestChangedSettings(_LabCase):
    servers = 1
    trusted_proxies = ()

    def test_the_next_deploy_loads_what_the_last_one_could_not(self) -> None:
        (server,) = self.lab.servers
        self.lab.shared["address"] = "192.0.2.101"
        no_reload = server.root / "no-reload"
        no_reload.touch()
        self.assertNotEqual(self.lab.deploy(server, True).returncode, 0)
        self.assertFalse(server.holds_shared())
        no_reload.unlink()

        self._changes(self.lab.deploy(server, True))

        self.assertTrue(server.holds_shared())


class TestRemovedProxy(_LabCase):
    servers = 1
    trusted_proxies = (FRONT_PROXY,)

    def setUp(self) -> None:
        self.lab.shared["trusted_proxies"] = [FRONT_PROXY]
        self._changes(self.lab.deploy(self.lab.servers[0], True))
        self.assertEqual(self._visitor(), FORGED)
        self.lab.shared["trusted_proxies"] = []

    def _visitor(self) -> str:
        received = self.lab.ask(FRONT_PROXY, {"X-Forwarded-For": FORGED})
        return received["x-forwarded-for"]

    def test_a_removed_proxy_loses_its_trust_after_a_failed_reload_too(self) -> None:
        (server,) = self.lab.servers
        self._fails_with_a_broken_proxy(lambda: self.lab.deploy(server, True))
        server.reload_proxy()
        self.assertEqual(self.lab.settle(8), [server])
        self.assertEqual(self._visitor(), FORGED)

        self._changes(self.lab.deploy(server, True))

        self.assertEqual(self._visitor(), FRONT_PROXY)

    def test_the_next_deploy_finishes_one_that_was_cut_off_before_the_reload(
        self,
    ) -> None:
        (server,) = self.lab.servers
        conf = server.files["KEEPALIVED_PROXY_CONF"]
        loaded = server.files["KEEPALIVED_PROXY_LOADED"]
        before = server.root / "before"
        written = server.root / "written"
        shutil.copyfile(conf, before)
        self._changes(self.lab.deploy(server, True))
        shutil.copyfile(conf, written)
        for path in (conf, loaded):
            shutil.copyfile(before, path)
        server.reload_proxy()
        self.assertEqual(self.lab.settle(8), [server])
        shutil.copyfile(written, conf)
        self.assertEqual(self._visitor(), FORGED)

        self._changes(self.lab.deploy(server, True))

        self.assertEqual(self._visitor(), FRONT_PROXY)


class TestRemoval(_LabCase):
    servers = 1
    trusted_proxies = ()

    def _left(self, server: Server) -> list[Path]:
        return [path for path in server.files.values() if path.exists()]

    def test_the_address_goes_when_the_host_leaves_the_group_and_not_before(
        self,
    ) -> None:
        (server,) = self.lab.servers

        kept = self.lab.run_last_stage(server, ["svc-net-keepalived"])
        self.assertEqual(self._changes(kept), 0)
        self.assertTrue(server.holds_shared())
        self.assertEqual(self._left(server), list(server.files.values()))

        removed = self.lab.run_last_stage(server, ["web-app-other"])
        self.assertGreater(self._changes(removed), 0)
        self.assertFalse(server.holds_shared())
        self.assertEqual(self._left(server), [])
        self.assertFalse((server.root / "enabled").exists())

        again = self.lab.run_last_stage(server, ["web-app-other"])
        self.assertEqual(self._changes(again), 0)

    def test_the_proxy_forgets_the_role_after_a_failed_reload_too(self) -> None:
        (server,) = self.lab.servers
        self._changes(self.lab.deploy(server, True))
        self.assertEqual(self.lab.health(server), "204")
        leave = partial(self.lab.run_last_stage, server, ["web-app-other"])
        self._fails_with_a_broken_proxy(leave)

        self._changes(leave())

        self.assertEqual(self.lab.health(server), "404")
        self.assertEqual(self._left(server), [])

    def test_what_a_failed_first_deploy_left_goes_too(self) -> None:
        (server,) = self.lab.servers
        self._changes(self.lab.run_last_stage(server, ["web-app-other"]))
        self.assertNotEqual(self.lab.deploy(server, False).returncode, 0)
        self.assertNotEqual(self._left(server), [])
        (server.root / "no-unit").touch()

        self._changes(self.lab.run_last_stage(server, ["web-app-other"]))

        self.assertEqual(self._left(server), [])


if __name__ == "__main__":
    unittest.main()
