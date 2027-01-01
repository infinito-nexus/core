"""Bring renewed certificates to the pods of the proxy, without a deploy.

The names, labels and content of the Secrets come from the functions the deploy
uses, and both apply as the same field manager. So the next deploy finds
nothing to change.

Exit codes:
    0: every server that answers serves the certificates of the folder. A
        warning names each server that does not answer, or says why unused
        Secrets stay.
    1: the new certificates did not reach every server that answers.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.kubernetes.errors import RenderError
from utils.kubernetes.folder import survey
from utils.kubernetes.model import MANAGER
from utils.kubernetes.rollout import (
    Progress,
    holds,
    judge,
    mounts,
    secrets_of,
    stays,
    volume_in,
)
from utils.kubernetes.written import (
    FOLDER_LIMIT,
    mounted,
    secret_manifest,
    written_files,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

ANSWER_SECONDS = 30
INSIST_SECONDS = 60
POLL_SECONDS = 5
JOURNAL_WARNING = "<4>"


class RenewalError(Exception):
    pass


def kubectl(command: list[str]) -> Callable[..., str]:
    """
    Args:
        command: kubectl with the arguments that choose the cluster and account.

    Returns:
        A function that calls it with more arguments and optional stdin,
        returns its output and raises ``RenewalError`` when it fails or does
        not end in time.
    """

    def run(arguments: list[str], data: str | None = None) -> str:
        try:
            done = subprocess.run(
                [*command, *arguments],
                input=data,
                capture_output=True,
                text=True,
                check=False,
                timeout=ANSWER_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise RenewalError(
                f"kubectl {arguments[0]}: no answer in {ANSWER_SECONDS} seconds"
            ) from exc
        if done.returncode:
            raise RenewalError(f"kubectl {arguments[0]}: {done.stderr.strip()}")
        return done.stdout

    return run


def insist(step: Callable[..., Any], *given: Any) -> Any:
    """
    Args:
        step: a call to the cluster that may run twice without harm.
        given: its arguments.

    Returns:
        What the step returns. The cluster refuses a call while it chooses a new
        leader, and when the DaemonSet changed since it was read.

    Raises:
        RenewalError: the step still fails after a minute.
    """
    end = time.monotonic() + INSIST_SECONDS
    while True:
        try:
            return step(*given)
        except RenewalError:
            if time.monotonic() >= end:
                raise
            time.sleep(POLL_SECONDS)


def names_of(volume: dict[str, Any]) -> set[str]:
    return {secret["name"] for secret in secrets_of(volume)}


def paths_of(volume: dict[str, Any]) -> set[str]:
    return {
        item["path"]
        for secret in secrets_of(volume)
        for item in secret.get("items", [])
    }


def way_back(
    pods: Iterable[dict[str, Any]],
    held: dict[str, Any],
    kept: dict[str, Any],
    wanted: dict[str, Any],
) -> dict[str, Any]:
    """
    Args:
        pods: the pods of the proxy before this run changes anything.
        held: the volume the DaemonSet asks for by then.
        kept: the volume that a run which did not finish took away, or an
            empty one.
        wanted: the volume this run brings.

    Returns:
        The volume a failed rollout returns to, empty when nothing but the wanted
        one is known. One that a ready pod mounts goes first, then the kept one.
        The held one goes last, because it never proved itself.
    """
    ready = [
        volume_in(pod["spec"], wanted["name"])
        for pod in pods
        if stays(pod) and holds(pod, "Ready")
    ]
    running = [secrets_of(volume) for volume in ready]
    proven = [volume for volume in (held, *ready) if secrets_of(volume) in running]
    others = (
        volume
        for volume in (*proven, kept, held)
        if secrets_of(volume) not in ([], secrets_of(wanted))
    )
    return next(others, {})


class Memory:
    """What a run leaves for the next one, in a file of the server that renews.

    Args:
        path: the file. It holds names and paths, and no key. A deploy deletes
            it.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> dict[str, Any]:
        """
        Returns:
            ``servers``, those that served the proxy or were lost when a run last
            ended well, and ``before`` and ``after``, the two volumes of a run
            that did not.

        Raises:
            RenewalError: the file is damaged.
        """
        known = {"servers": [], "before": {}, "after": {}}
        if not self.path.exists():
            return known
        try:
            return {**known, **json.loads(self.path.read_text(encoding="utf-8"))}
        except ValueError as exc:
            raise RenewalError(f"{self.path} is damaged, delete it: {exc}") from exc

    def write(self, **known: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".new")
        fresh.write_text(json.dumps(known), encoding="utf-8")
        fresh.replace(self.path)


class Proxy:
    """The workload of the proxy in the cluster.

    Args:
        run: calls kubectl, see ``kubectl``.
        namespace: the namespace of the proxy.
        workload: the name of its DaemonSet.
        timeout: seconds the rollout may take.
    """

    def __init__(
        self, run: Callable[..., str], namespace: str, workload: str, timeout: int
    ) -> None:
        self.run = run
        self.scope = ["--namespace", namespace]
        self.target = f"daemonset/{workload}"
        self.timeout = timeout

    def get(self, what: str, *more: str) -> dict[str, Any]:
        return json.loads(self.run(["get", what, *more, *self.scope, "-o", "json"]))

    def read(self) -> dict[str, Any]:
        return self.get(self.target)

    def look(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """
        Returns:
            The DaemonSet and its pods.
        """
        held = self.read()
        labels = held["spec"]["selector"]["matchLabels"]
        selector = ",".join(f"{key}={value}" for key, value in labels.items())
        return held, self.get("pods", "--selector", selector)["items"]

    def apply(self, items: Iterable[dict[str, Any]]) -> None:
        document = {"apiVersion": "v1", "kind": "List", "items": list(items)}
        self.run(
            [
                "apply",
                "--server-side",
                "--force-conflicts",
                f"--field-manager={MANAGER}",
                "-f",
                "-",
            ],
            json.dumps(document),
        )

    def mount(self, held: dict[str, Any], volume: dict[str, Any]) -> None:
        """
        Args:
            held: the DaemonSet as the cluster reported it. Its version goes
                along, so the cluster refuses the change when a deploy was faster.
            volume: the volume that replaces the one of the same name.
        """
        metadata, spec = held["metadata"], held["spec"]
        pod = spec["template"]["spec"]
        volumes = [
            volume if item["name"] == volume["name"] else item
            for item in pod["volumes"]
        ]
        template = {**spec["template"], "spec": {**pod, "volumes": volumes}}
        kept = ("name", "namespace", "labels", "resourceVersion")
        self.apply(
            [
                {
                    "apiVersion": held["apiVersion"],
                    "kind": held["kind"],
                    "metadata": {key: metadata[key] for key in kept},
                    "spec": {**spec, "template": template},
                }
            ]
        )

    def swap(self, old: dict[str, Any], new: dict[str, Any]) -> bool:
        """
        Args:
            old: the volume the DaemonSet asks for, as far as this run knows.
            new: the volume that replaces it.

        Returns:
            Whether the DaemonSet asks for the new one now. When it asks for a
            third one, a deploy was faster and nothing is changed.
        """
        held = self.read()
        pod = held["spec"]["template"]["spec"]
        if mounts(pod, new):
            return True
        if not mounts(pod, old):
            return False
        self.mount(held, new)
        return True

    def progress(self, volume: dict[str, Any]) -> Progress:
        """
        Args:
            volume: the volume every server is to mount.

        Returns:
            How far the rollout is. A cluster that does not answer is waited for.
        """
        try:
            return judge(*self.look(), volume)
        except RenewalError as exc:
            return Progress(str(exc))

    def wait(self, volume: dict[str, Any]) -> Progress:
        """
        Args:
            volume: the volume every server is to mount.

        Returns:
            The end of the rollout, once every server that answers serves the
            certificates. A lost server has to be seen twice, because the pods
            are read a moment after the numbers of the DaemonSet.

        Raises:
            RenewalError: the time is over before that.
        """
        end = time.monotonic() + self.timeout
        last = None
        while True:
            progress = self.progress(volume)
            is_late = time.monotonic() >= end
            is_sure = is_late or not progress.lost or progress == last
            if not progress.missing and is_sure:
                return progress
            if is_late:
                raise RenewalError(f"after {self.timeout} seconds: {progress.missing}")
            last = progress
            time.sleep(POLL_SECONDS)

    def delete(self, names: Iterable[str]) -> str:
        """
        Args:
            names: Secrets that no pod mounts any more.

        Returns:
            Why they stay, in words; empty when they are gone.
        """
        gone = [f"secret/{name}" for name in sorted(names)]
        if gone:
            command = ["delete", *self.scope, "--ignore-not-found", *gone]
            try:
                insist(self.run, command)
            except RenewalError as exc:
                return f"Unused Secrets stay until the next deploy: {exc}"
        return ""


def volume_of(workload: dict[str, Any], name: str) -> dict[str, Any]:
    volume = volume_in(workload["spec"]["template"]["spec"], name)
    if not volume:
        raise RenewalError(f"the proxy mounts no volume {name!r}; deploy it first")
    return volume


def put_back(proxy: Proxy, volume: dict[str, Any], refused: dict[str, Any]) -> str:
    """
    Args:
        proxy: the workload in the cluster.
        volume: the volume that was in service.
        refused: the volume whose pods did not start. When the proxy mounts
            another one by now, a deploy was faster and nothing is changed.

    Returns:
        What became of it, in words.
    """
    try:
        if not insist(proxy.swap, refused, volume):
            return "a deploy changed the proxy meanwhile, so nothing was put back"
    except RenewalError as exc:
        return f"not put back, the next run tries again: {exc}"
    left = proxy.delete(names_of(refused) - names_of(volume))
    back = "the proxy returns to the certificates from before"
    return "\n".join(filter(None, [back, left]))


def renew(
    proxy: Proxy, memory: Memory, role: str, folder: str, archive: str
) -> tuple[bool, str]:
    """
    Args:
        proxy: the workload in the cluster.
        memory: what the run before left.
        role: the role id of the proxy, which is also its namespace.
        folder: the certificate folder, written as the deploy mounts it.
        archive: the only other folder its links may lead to.

    Returns:
        Whether a server got another certificate, and a warning, empty when
        there is none. The Secrets of before stay as long as a server is lost,
        because its old pod may start again.

    Raises:
        RenewalError: a server that answers did not get the certificates.
    """
    files = survey(Path(folder), FOLDER_LIMIT, [folder, archive])
    if not files:
        raise RenewalError(f"{folder} holds no certificate")
    wanted = mounted(role, folder, folder, written_files(files))
    workload, pods = insist(proxy.look)
    held = volume_of(workload, wanted.volume["name"])
    gone = paths_of(held) - paths_of(wanted.volume)
    if gone:
        raise RenewalError(
            f"{folder} lost {', '.join(sorted(gone))}; only a deploy takes files away"
        )
    known = memory.read()
    is_unfinished = secrets_of(known["after"]) == secrets_of(held)
    kept = known["before"] if is_unfinished else {}
    before = way_back(pods, held, kept, wanted.volume)
    if secrets_of(held) != secrets_of(wanted.volume):
        secrets = [
            secret_manifest(role, name, data, wanted.sources[name])
            for name, data in wanted.secrets.items()
        ]
        insist(proxy.apply, secrets)
        memory.write(servers=known["servers"], before=before, after=wanted.volume)
        if not insist(proxy.swap, held, wanted.volume):
            raise RenewalError("a deploy changed the proxy meanwhile")
    try:
        done = proxy.wait(wanted.volume)
    except RenewalError as exc:
        if not before:
            raise
        raise RenewalError(f"{exc}\n{put_back(proxy, before, wanted.volume)}") from exc
    serving = {*done.servers} - {*done.lost}
    lost = {*done.lost, *known["servers"]} - serving
    memory.write(servers=sorted(serving | lost))
    changed = bool(before)
    if lost:
        return changed, (
            f"No answer from {', '.join(sorted(lost))}. The cluster brings the "
            "certificates there when the server is back. If it is gone for good, "
            "the next deploy ends this warning."
        )
    older = [volume_in(pod["spec"], wanted.volume["name"]) for pod in pods]
    replaced = set().union(*map(names_of, (held, before, *older)))
    return changed, proxy.delete(replaced - wanted.secrets.keys())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True)
    parser.add_argument("--workload", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--archive", required=True)
    parser.add_argument("--timeout", type=int, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--kubectl", required=True)
    parser.add_argument("--kubeconfig", default="")
    parser.add_argument("--account", default="")
    args = parser.parse_args(argv)
    command = [args.kubectl]
    if args.kubeconfig:
        command.append(f"--kubeconfig={args.kubeconfig}")
    if args.account:
        command.append(f"--as={args.account}")
    proxy = Proxy(kubectl(command), args.role, args.workload, args.timeout)
    try:
        changed, warning = renew(
            proxy, Memory(args.state), args.role, args.folder, args.archive
        )
    except (OSError, ValueError, RenderError, RenewalError) as exc:
        print(f"The certificates did not reach every server: {exc}", file=sys.stderr)
        return 1
    print("The proxy serves the new certificates." if changed else "Nothing is new.")
    if warning:
        print(f"{JOURNAL_WARNING}{warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
