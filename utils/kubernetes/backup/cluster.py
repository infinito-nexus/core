from __future__ import annotations

import base64
import json
import re
import secrets
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from utils.kubernetes.backup.errors import BackupError, LostError
from utils.kubernetes.backup.programs import (
    KEEP_RESULT,
    TELL_RESULT,
    WHILE_AWAITED,
    program,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

ASK_SECONDS = 30
CHUNK = 1024 * 1024
ENDED = ("Failed", "Succeeded")
FORBIDDEN = "(Forbidden)"
OBJECT_NAME = re.compile(r"[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?")
POLL_SECONDS = 2
RESULTS = "/dev/shm"  # noqa: S108 - in memory, writable in every pod and gone with it
SHELL = "bash"
_PENDING = ("absent", "running")
_ENDS = {"absent": "did not begin", "lost": "ended without a result"}


def selector_of(labels: dict[str, str]) -> str:
    """
    Args:
        labels: label names and their values.

    Returns:
        The selector that finds what carries all of them.
    """
    return ",".join(f"{key}={value}" for key, value in labels.items())


@dataclass(frozen=True)
class Pod:
    """
    Attributes:
        namespace: the namespace of the pod.
        name: the name of the pod.
        container: the container in it.
        shell: the shell of its image that knows ``pipefail``.
    """

    namespace: str
    name: str
    container: str
    shell: str


class Cluster:
    """
    Args:
        command: kubectl with the arguments that choose the cluster and account.
        answer_seconds: how long a call may take.
        copy_seconds: how long a program in a pod may take.
    """

    def __init__(
        self, command: Iterable[str], answer_seconds: int, copy_seconds: int
    ) -> None:
        self.command = [*command]
        self.answer_seconds = answer_seconds
        self.copy_seconds = copy_seconds

    def run(self, arguments: list[str], data: str | None = None) -> str:
        return self.run_longer(0, arguments, data)

    def run_longer(
        self, seconds: int, arguments: list[str], data: str | None = None
    ) -> str:
        """
        Args:
            seconds: how long the call may take beyond ``answer_seconds``.
            arguments: what kubectl is asked for.
            data: its input.

        Returns:
            What it prints.

        Raises:
            BackupError: it fails or does not end in time.
        """
        limit = self.answer_seconds + seconds
        try:
            done = subprocess.run(
                [*self.command, *arguments],
                input=data,
                capture_output=True,
                text=True,
                check=False,
                timeout=limit,
            )
        except subprocess.TimeoutExpired as exc:
            raise BackupError(
                f"kubectl {arguments[0]}: no answer in {limit} seconds"
            ) from exc
        if done.returncode:
            raise BackupError(f"kubectl {arguments[0]}: {done.stderr.strip()}")
        return done.stdout

    def check_account(self, start_seconds: int) -> None:
        """
        Args:
            start_seconds: how long a pod may take to start or to stop.

        Raises:
            BackupError: its token may end before one more volume is copied and
                the app runs again. An account without a token, or with one that
                names no end, passes.
        """
        seconds = self.copy_seconds + 3 * start_seconds
        wanted = "jsonpath={.users[0].user.token}"
        token = self.run(["config", "view", "--raw", "--minify", "-o", wanted])
        end = _end_of(token.strip())
        if end is not None and end < time.time() + seconds:
            raise BackupError(
                f"the token of the deploy account ends at "
                f"{datetime.fromtimestamp(end, UTC):%Y-%m-%d %H:%M} UTC, and {seconds} "
                "seconds are needed; store a new one and deploy"
            )

    def has_namespace(self, name: str) -> bool:
        """
        Args:
            name: the name of a namespace.

        Raises:
            LostError: the account may not look. Its right ends with the
                namespace, so this is also what a lost one looks like.
            BackupError: the cluster does not answer.
        """
        wanted = ["get", "namespace", name, "--ignore-not-found", "-o", "name"]
        try:
            return bool(self.run(wanted).strip())
        except BackupError as exc:
            if FORBIDDEN not in str(exc):
                raise
            raise LostError(
                f"the cluster lost its namespace {name}, or the account of the "
                "deploy has no right to it"
            ) from exc

    def listed(
        self, namespace: str, kind: str, labels: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """
        Args:
            namespace: the namespace of the app.
            kind: the kind of the objects.
            labels: what they carry, every one without any.

        Returns:
            The objects. Their names become folders on this host.

        Raises:
            BackupError: the cluster does not answer, or gives a name that
                Kubernetes allows for no object or for one only.
        """
        chosen = ["--selector", selector_of(labels)] if labels else []
        output = self.run(
            ["get", kind, "--namespace", namespace, *chosen, "-o", "json"]
        )
        items = json.loads(output)["items"]
        names = [item["metadata"]["name"] for item in items]
        for name in names:
            if not OBJECT_NAME.fullmatch(name) or names.count(name) > 1:
                raise BackupError(f"{name!r} is no name for one of the {kind}")
        return items

    def pods_of(self, namespace: str, workload: dict[str, Any]) -> list[dict[str, Any]]:
        """
        Args:
            namespace: the namespace of the app.
            workload: one of its Deployments.

        Returns:
            Its pods, without those that ended and are only still listed.
        """
        labels = workload["spec"]["selector"]["matchLabels"]
        return [
            pod
            for pod in self.listed(namespace, "pods", labels)
            if pod["status"].get("phase") not in ENDED
        ]

    def wait(
        self, seconds: int, look: Callable[[], Any], failure: Callable[[], str]
    ) -> Any:
        """
        Args:
            seconds: how long to look.
            look: returns something true once the wait is over.
            failure: says what is still missing when the time is over.

        Returns:
            What ``look`` returned last.
        """
        end = time.monotonic() + seconds
        while not (found := look()):
            if time.monotonic() >= end:
                raise BackupError(f"after {seconds} seconds: {failure()}")
            time.sleep(POLL_SECONDS)
        return found

    def _call(self, pod: Pod, name: str, *arguments: str) -> list[str]:
        return [*self.command, *self._exec(pod, name, *arguments)]

    @staticmethod
    def _exec(pod: Pod, name: str, *arguments: str) -> list[str]:
        return [
            "exec",
            "--stdin",
            "--namespace",
            pod.namespace,
            pod.name,
            "--container",
            pod.container,
            "--",
            pod.shell,
            "-c",
            program(name),
            pod.shell,
            *arguments,
        ]

    @contextmanager
    def _limited(
        self, call: subprocess.Popen[bytes], name: str, seconds: int
    ) -> Iterator[threading.Event]:
        """
        Args:
            call: the running program.
            name: its file, named in an error.
            seconds: how long it may run.

        Yields:
            What is set once that time is over.

        Raises:
            BackupError: it did not end in time.
        """
        is_late = threading.Event()

        def end() -> None:
            is_late.set()
            call.kill()

        timer = threading.Timer(seconds, end)
        timer.start()
        try:
            yield is_late
        except BackupError as exc:
            if is_late.is_set():
                raise BackupError(f"{name} did not end in {seconds} seconds") from exc
            raise
        finally:
            timer.cancel()

    def pull(
        self,
        pod: Pod,
        name: str,
        *arguments: str,
        sink: Callable[[bytes], Any],
        seconds: int | None = None,
    ) -> str:
        """
        Args:
            pod: where the program runs.
            name: the file of the program. Its input is open and empty until it
                ends, so a dump that is given up here ends in the pod too.
            arguments: what the program is given.
            sink: takes what it writes, piece by piece.
            seconds: how long it may run, ``copy_seconds`` without it.

        Returns:
            What the program says on its error channel.
        """
        with (
            tempfile.TemporaryFile() as said,
            subprocess.Popen(
                self._call(pod, WHILE_AWAITED, program(name), *arguments),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=said,
            ) as call,
            self._limited(call, name, seconds or self.copy_seconds),
        ):
            try:
                while chunk := call.stdout.read(CHUNK):
                    sink(chunk)
            except BaseException:
                call.kill()
                raise
            return _ended(call, name, said)

    def push(
        self, pod: Pod, name: str, *arguments: str, source: Iterable[bytes]
    ) -> str:
        """
        Args:
            pod: where the program runs.
            name: the file of the program.
            arguments: what the program is given.
            source: its input, piece by piece.

        Returns:
            What the program prints.

        Raises:
            BackupError: it failed, or nobody knows how it ended. The pod keeps the
                result and is asked for it, because a connection that went through
                another server can end without the answer or lose it unnoticed.
        """
        key = secrets.token_hex(8)
        with (
            tempfile.TemporaryFile() as said,
            subprocess.Popen(
                self._call(pod, KEEP_RESULT, RESULTS, key, program(name), *arguments),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=said,
            ) as call,
            self._limited(call, name, self.copy_seconds) as is_late,
        ):
            try:
                with suppress(BrokenPipeError):
                    for chunk in source:
                        call.stdin.write(chunk)
            except BaseException:
                call.kill()
                raise
            finally:
                with suppress(BrokenPipeError):
                    call.stdin.close()
            try:
                code, words = self._result(pod, key, call, is_late)
            finally:
                call.kill()
            if code != "0":
                raise BackupError(
                    ": ".join(
                        filter(
                            None,
                            (
                                f"{name} {_ENDS.get(code, f'ended with {code}')}",
                                words.strip(),
                                _text(said).strip(),
                            ),
                        )
                    )
                )
            return words

    def _told(self, pod: Pod, key: str) -> tuple[str, str]:
        """
        Args:
            pod: where the program runs.
            key: the name of its result.

        Returns:
            What the pod says about it now.

        Raises:
            BackupError: it says nothing.
        """
        told = self.run(self._exec(pod, TELL_RESULT, RESULTS, key))
        state, _, words = told.partition("\n")
        if not state:
            raise BackupError(f"{pod.name} gives an empty answer")
        return state, words

    def _result(
        self,
        pod: Pod,
        key: str,
        call: subprocess.Popen[bytes],
        is_late: threading.Event,
    ) -> tuple[str, str]:
        """
        Args:
            pod: where the program runs.
            key: the name of its result.
            call: the call that brought it its input. It may end long before the
                program does, or never.
            is_late: set once the program may run no longer.

        Returns:
            The code it ended with or a key of ``_ENDS``, and what it printed or
            said.

        Raises:
            BackupError: the cluster does not answer any more, or the program still
                runs when its time is over.
        """
        heard = time.monotonic()
        while True:
            with suppress(subprocess.TimeoutExpired):
                call.wait(ASK_SECONDS)
            is_over = call.poll() is not None
            try:
                state, words = self._told(pod, key)
            except BackupError:
                if time.monotonic() > heard + 2 * self.answer_seconds:
                    raise
            else:
                heard = time.monotonic()
                if state not in _PENDING or (is_over and state == "absent"):
                    return state, words
                if is_late.is_set():
                    raise BackupError(f"{pod.name} still runs it")
            if is_over:
                time.sleep(POLL_SECONDS)

    def hold(self, pod: Pod, name: str, *arguments: str) -> None:
        """
        Args:
            pod: where the program runs.
            name: the file of the program. Its input stays open without a byte
                until it ends, so an end of the input tells it that nobody waits
                for it any more.
            arguments: what the program is given.
        """
        with (
            tempfile.TemporaryFile() as said,
            subprocess.Popen(
                self._call(pod, name, *arguments),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=said,
            ) as call,
            self._limited(call, name, self.copy_seconds),
        ):
            _ended(call, name, said)


def _end_of(token: str) -> int | None:
    """
    Args:
        token: what the account shows to the cluster.

    Returns:
        When it ends, in seconds since 1970, ``None`` when it does not say.
    """
    body = token.partition(".")[2].partition(".")[0]
    with suppress(ValueError):
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return claims.get("exp") if isinstance(claims, dict) else None
    return None


def _text(file: Any) -> str:
    file.seek(0)
    return file.read().decode(errors="replace")


def _ended(call: subprocess.Popen[bytes], name: str, said: Any) -> str:
    code = call.wait()
    words = _text(said)
    if code:
        raise BackupError(f"{name} ended with {code}: {words.strip()}")
    return words
