from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils.failover.checker import CheckerRun, parse_checker_output
from utils.roles.db.faults.clients import (
    ARRIVING,
    ASKED,
    CUT,
    HELD,
    SIGNAL_FILE,
    TEST_LABEL,
    WRITER,
    Client,
    cast,
    connection,
    manifests,
)
from utils.roles.db.faults.cluster import POLL_SECONDS, Cluster, RoundError
from utils.roles.db.faults.records import Records
from utils.roles.db.faults.setting import (
    CHANGE,
    ENTRY,
    LOSS,
    MOVE,
    PLANNED,
    POD,
    SERVER_FAULTS,
    TWO,
    Setting,
)
from utils.roles.db.faults.verdict import (
    goes_on,
    held_records,
    is_steady,
    late_writes,
    longest_gap_s,
    lost,
    moved_s,
    outage_s,
    pauses,
    stuck,
    waited_s,
)
from utils.roles.db.kubernetes import WRITER_SUFFIX, service_host

if TYPE_CHECKING:
    from collections.abc import Mapping

CLIENT_KINDS = ("pod", "secret", "configmap", "networkpolicy")
ALONE_SECONDS = 60
BEHIND_SECONDS = 10
CATCH_UP_SECONDS = 15
WARM_WRITES = 25
START_SECONDS = 120
ASK_AFTER_MS = 5000
QUIET_MS = 20000
RECORD_EVERY_MS = 30000
WHOLE_SECONDS = 900
CHANGE_SECONDS = 1800


def now_ms() -> int:
    return time.time_ns() // 1_000_000


class Round:
    """
    Args:
        cluster: the database cluster.
        setting: what all rounds share.
        fault: one of ``FAULTS``.
        name: the id of the round.
    """

    def __init__(
        self, cluster: Cluster, setting: Setting, fault: str, name: str
    ) -> None:
        self.cluster = cluster
        self.setting = setting
        self.fault = fault
        self.name = name
        self.clients: list[Client] = []
        self.texts: dict[str, str] = {}
        self.hit: list[str] = []
        self.found: dict[str, Any] = {}
        self.records = Records(
            cluster,
            setting.sources,
            setting.fault_command,
            setting.application,
            f"{TEST_LABEL}={name}",
            name,
        )
        self.began = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def causes(self, actions: tuple[str, ...], node: str) -> None:
        for action in actions:
            subprocess.run(
                [*shlex.split(self.setting.fault_command), action, node],
                check=True,
                capture_output=True,
                timeout=120,
            )

    def start(self, node: str) -> str:
        """
        Args:
            node: the server of the writer.

        Returns:
            The database the clients write to.
        """
        cluster, setting = self.cluster, self.setting
        application = setting.application
        stays = next(
            name
            for name in sorted(cluster.servers())
            if name != node and name not in self.hit
        )
        self.clients = cast(
            next(iter(self.hit), node),
            stays,
            cut=self.fault == "cut",
            direct=setting.direct,
            pairs=setting.pairs,
            kinds=(ARRIVING,) if self.fault == ENTRY else HELD,
        )
        login = cluster.login(application)
        database = cluster.database(application)
        hosts = {
            "proxy": service_host(setting.service, cluster.namespace),
            "direct": service_host(cluster.name + WRITER_SUFFIX, cluster.namespace),
            "address": cluster.address(setting.service),
        }
        document = manifests(
            application,
            self.name,
            setting.image,
            self.clients,
            setting.scripts,
            {
                key: connection(host, setting.port, login, database)
                for key, host in hosts.items()
            },
            setting.watch_seconds + WHOLE_SECONDS,
        )
        cluster.call(
            "create",
            "--filename=-",
            data=json.dumps({"apiVersion": "v1", "kind": "List", "items": document}),
        )
        return database

    def look(self, *, cut: bool = False) -> None:
        for client in self.clients:
            if (client.name == CUT) != cut:
                continue
            try:
                self.texts[client.name] = self.cluster.call(
                    "logs", f"{self.name}-{client.name}", f"--namespace={self.app}"
                )
            except RoundError:
                continue

    @property
    def app(self) -> str:
        return self.setting.application

    def writes(self, name: str) -> CheckerRun:
        return parse_checker_output(self.texts.get(name, ""))

    def held(self) -> dict[str, dict[str, int]]:
        return {
            client.name: held_records(self.texts.get(client.name, ""))
            for client in self.clients
            if client.kind != WRITER
        }

    def silent(self) -> list[str]:
        """
        Returns:
            The clients of the proxy that wait and would never learn that
            their connection is gone.
        """
        held = self.held()
        gone = self.setting.takes_writer(self.fault, held)
        return stuck(held, writer_gone=gone)

    def warm(self) -> None:
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            self.look()
            self.look(cut=True)
            writers = [c.name for c in self.clients if c.kind == WRITER]
            if all(len(self.writes(name).acks) >= WARM_WRITES for name in writers) and (
                all("open" in seen for seen in self.held().values())
            ):
                return
            time.sleep(POLL_SECONDS)
        last = {name: text.splitlines()[-1:] for name, text in self.texts.items()}
        raise RoundError(f"the clients of {self.name} did not start: {last}")

    def tell(self, name: str, *command: str) -> None:
        self.cluster.call(
            "exec", f"{self.name}-{name}", f"--namespace={self.app}", "--", *command
        )

    def ask(self) -> bool:
        """
        Returns:
            Whether the API passed the word on to every client.
        """
        try:
            for client in self.clients:
                if client.kind in ASKED:
                    self.tell(client.name, "touch", SIGNAL_FILE)
        except RoundError:
            return False
        return True

    def record(self, since_ms: int, database: str) -> None:
        """
        Args:
            since_ms: the moment of the fault.
            database: the database the clients write to.
        """
        self.records.keep(f"{(now_ms() - since_ms) // 1000:04}s", database)

    def watch(self, since_ms: int, database: str) -> None:
        """
        Args:
            since_ms: the moment of the fault.
            database: the database the clients write to.
        """
        asked = False
        recorded_ms = since_ms
        while now_ms() - since_ms < self.setting.watch_seconds * 1000:
            if not asked and now_ms() - since_ms >= ASK_AFTER_MS:
                asked = self.ask()
            self.look()
            if self.silent() and now_ms() - recorded_ms >= RECORD_EVERY_MS:
                recorded_ms = now_ms()
                self.record(since_ms, database)
            back = self.fault == LOSS or all(
                {"works", "answered"} & seen.keys() for seen in self.held().values()
            )
            steady = is_steady(self.writes(WRITER), since_ms, now_ms(), QUIET_MS)
            if asked and back and steady:
                return
            time.sleep(POLL_SECONDS)

    def finish(self, *, cut: bool) -> None:
        """
        Args:
            cut: whether to end the client beside the old writer. The API may
                need a while to reach its server again.

        Raises:
            RoundError: the client did not get the word.
        """
        deadline = time.monotonic() + START_SECONDS
        while True:
            try:
                self.tell(CUT if cut else WRITER, "kill", "-USR1", "1")
                break
            except RoundError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(POLL_SECONDS)
        self.read_back(cut=cut)

    def read_back(self, *, cut: bool) -> None:
        """
        Args:
            cut: whether the client beside the old writer reads back.
        """
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            self.look(cut=cut)
            if self.writes(CUT if cut else WRITER).done:
                return
            time.sleep(POLL_SECONDS)

    def clean(self, *kinds: str) -> None:
        self.cluster.call(
            "delete",
            ",".join(kinds),
            f"--namespace={self.app}",
            f"--selector={TEST_LABEL}={self.name}",
            "--force",
            "--grace-period=0",
            "--wait=false",
        )

    def fall_behind(self, replicas: Mapping[str, str]) -> None:
        """
        Args:
            replicas: the server of each replica.
        """
        chosen = max(pod for pod, node in replicas.items() if node not in self.hit)
        self.cluster.hold_back(
            chosen, self.setting.behind, BEHIND_SECONDS + CATCH_UP_SECONDS
        )
        time.sleep(BEHIND_SECONDS)
        self.found["behind"] = {
            "replica": chosen,
            "bytes": self.cluster.bytes_behind(chosen),
        }

    def lose(self, node: str) -> None:
        kind = "dead" if self.fault == TWO else self.fault
        self.cluster.lost.add(node)
        self.causes(SERVER_FAULTS[kind][0], node)

    def bring_back(self, node: str) -> None:
        kind = "dead" if self.fault == TWO else self.fault
        self.causes(SERVER_FAULTS[kind][1], node)
        self.cluster.lost.discard(node)

    def bring_all_back(self) -> None:
        """
        Raises:
            RoundError: a server did not come back. The others did.
        """
        errors = []
        for node in sorted(self.cluster.lost):
            try:
                self.bring_back(node)
            except subprocess.SubprocessError as error:
                errors.append(f"{node}: {error}")
        if errors:
            raise RoundError(f"not every server is back: {'; '.join(errors)}")

    def cause(self, pod: str, database: str) -> int:
        """
        Args:
            pod: the pod of the writer.
            database: the database the clients write to.

        Returns:
            The moment the times count from: the fault, or the return of the
            first of two servers.
        """
        since = now_ms()
        for node in self.hit:
            self.lose(node)
        if self.fault == TWO:
            gone = now_ms()
            time.sleep(ALONE_SECONDS)
            since = now_ms()
            self.bring_back(self.hit[-1])
            self.found["alone_ms"] = [gone, since]
        elif self.fault == POD:
            self.cluster.remove(pod)
        elif self.fault == MOVE:
            self.cluster.move_writer(pod)
        elif self.fault == ENTRY:
            self.cluster.delete_proxy(self.clients[0].node)
        elif self.fault == CHANGE:
            subprocess.run(
                shlex.split(self.setting.change),
                check=True,
                stdout=sys.stderr,
                timeout=CHANGE_SECONDS,
            )
        elif self.fault == LOSS:
            self.found["deleted_on_purpose"] = self.cluster.drop_write(
                database, self.writes(WRITER)
            )
        return since

    def run(self) -> dict[str, Any]:
        """
        Returns:
            What the clients saw, as one record.

        Raises:
            RoundError: the round broke off. The pods of the clients stay, so
                their logs can be read, but their logins go.
        """
        kinds = ("secret",)
        try:
            record = self.measure()
            kinds = CLIENT_KINDS
        finally:
            try:
                self.records.logs(self.began)
            finally:
                self.clean(*kinds)
        return record

    def measure(self) -> dict[str, Any]:
        cluster = self.cluster
        cluster.wait_whole(WHOLE_SECONDS)
        pod, node = cluster.writer()
        replicas = cluster.replicas()
        places = cluster.places()
        self.hit = self.setting.servers(self.fault, node, replicas)
        database = self.start(node)
        self.warm()
        if self.setting.behind:
            self.fall_behind(replicas)
        try:
            since = self.cause(pod, database)
            self.watch(since, database)
            if self.silent():
                self.record(since, database)
            self.finish(cut=False)
            self.found["stuck"] = self.silent()
            self.found["writes_again"] = goes_on(self.writes(WRITER), since)
            after, _node = cluster.writer()
        finally:
            joined = now_ms()
            self.bring_all_back()
        whole = cluster.wait_whole(WHOLE_SECONDS)
        if not self.writes(WRITER).done:
            self.read_back(cut=False)
        alone = self.found.pop("alone_ms", None)
        record = {
            "round": self.name,
            "fault": self.fault,
            "writer": f"{pod} on {node}",
            "hit": self.hit,
            "new_writer": after,
            "places": places,
            "whole_again_s": round(whole, 1),
            "records": str(self.records.folder),
            "target_s": self.setting.target(self.fault),
            **self.counted(since),
            **self.found,
        }
        if alone is not None:
            writes = self.writes(WRITER).acks.values()
            record["confirmed_with_two_gone"] = sum(
                alone[0] < stamp < alone[1] for stamp in writes
            )
        if self.fault == "cut":
            record |= self.beside(since, joined)
        return record

    def counted(self, since_ms: int) -> dict[str, Any]:
        run, held = self.writes(WRITER), self.held()
        return {
            "waited_s": waited_s(
                run,
                held,
                since_ms,
                planned=self.fault in PLANNED,
                writer_gone=self.setting.takes_writer(self.fault, held),
            ),
            "outage_s": outage_s(run, since_ms),
            "longest_gap_s": longest_gap_s(run, since_ms),
            "pauses_s": [
                [
                    round((before - since_ms) / 1000, 1),
                    round((after - since_ms) / 1000, 1),
                ]
                for before, after in pauses(run, since_ms)
            ],
            "confirmed": len(run.acks),
            "missing": lost(run),
            "held": {
                name: {
                    word: round((stamp - since_ms) / 1000, 1)
                    for word, stamp in seen.items()
                    if stamp > since_ms
                }
                for name, seen in held.items()
            },
        }

    def beside(self, since_ms: int, joined_ms: int) -> dict[str, Any]:
        self.finish(cut=True)
        cut, other = self.writes(CUT), self.writes(WRITER)
        outage = moved_s(other, since_ms)
        moved = since_ms + round(outage * 1000) if outage else joined_ms
        during = [stamp for stamp in cut.acks.values() if since_ms < stamp < joined_ms]
        return {
            "cut_side": {
                "confirmed_during_cut": len(during),
                "last_confirmed_s": round((max(during) - since_ms) / 1000, 1)
                if during
                else None,
                "confirmed_after_the_move": len(late_writes(cut, moved, joined_ms)),
                "missing": lost(cut),
            }
        }
