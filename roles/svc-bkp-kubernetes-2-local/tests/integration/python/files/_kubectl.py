"""
Usage: _kubectl.py FOLDER ARGUMENTS...

The folder holds ``cluster.json``, a folder per volume below ``volumes``, a file
per database below ``databases`` and ``calls``, one line per change. With a file
``strict`` the account has no right where there is no namespace, a file below
``unreachable`` has the name of a namespace nobody can ask for, and a file
``token`` holds what it shows to the cluster. The programs of the backup run for
real, on these folders and with ``fixtures/pod`` in the place of the image: a
database is a file, and tar sets no rights, like the one of busybox. A central
engine has ``fixtures/engine`` in the place of its image, and a folder per
database below ``engine``.

``cluster.json`` maps a namespace to its ``deployments`` and ``claims``, to
``pods``, those of the backup, and to what goes wrong in it:

    engine: the central engine that every claim of the namespace belongs to
    instances: the role of each of its instances
    lost: the instance on a server that is gone. The first program that nobody
        answers for makes the other instance the writer.
    unmountable: claims no server can mount
    cut: how many bytes a longer answer loses at its end, without an error
    dies_in: the file of a program that goes on without its kubectl. It has every
        byte of its input by then, or none when the input stays open. The pod is
        replaced afterwards, so it knows no result of a replay.
    unanswered: the file of a program whose kubectl loses the answer
    mute: whether every program prints nothing, without an error
    silent: databases whose dump ends early
    stuck_in: the file of a dump that stops with every table locked, and leaves the
        number of its process in ``dumping``. It hears of the end of its kubectl
        by its input alone.
    pause: seconds a program takes
    kib: what a volume says it takes
    late: Deployments that are never ready
    taken: the administrator that owns a database of the engine from the moment a
        Deployment stops, by the name of the database
    refused: how many calls in a row fail, from the first one on that starts a
        Deployment
    refusal: what these calls print
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from utils.kubernetes.backup.cluster import RESULTS
from utils.kubernetes.backup.programs import STATEMENTS, TELL_RESULT
from utils.kubernetes.backup.programs import program as text_of
from utils.kubernetes.engines import ENGINES

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOOLS = FIXTURES / "pod"
ENGINE_TOOLS = FIXTURES / "engine"
ALONE = 'bash "$@"; echo "ended alone" >>"${CALLS}"'
MOUNTS = "/volumes/"


def marks_of(engine, part=None):
    """
    Args:
        engine: a central engine, which is also the name of its cluster.
        part: what an instance is, none for a claim.
    """
    known = ENGINES[engine]
    is_writer = part == "primary"
    return {**known.marks, known.label: engine, **(known.writer if is_writer else {})}


VOLUME = "/volume"


def selected(labels, selector):
    wanted = dict(part.split("=") for part in selector.split(",")) if selector else {}
    return wanted.items() <= labels.items()


def pods_of(space):
    for item in space["deployments"]:
        name = item["metadata"]["name"]
        if item["spec"]["replicas"]:
            yield {
                "metadata": {
                    "name": f"{name}-0",
                    "labels": item["spec"]["selector"]["matchLabels"],
                },
                "spec": {"nodeName": "server-1"},
                "status": {"phase": "Running"},
            }
    for name, part in space.get("instances", {}).items():
        yield {
            "metadata": {"name": name, "labels": marks_of(space["engine"], part)},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]},
        }
    yield from space["pods"]


class Kubectl:
    def __init__(self, folder):
        self.folder = folder
        with (folder / "cluster.json").open() as cluster:
            self.cluster = json.load(cluster)

    def keep(self):
        fresh = self.folder / "cluster.new"
        fresh.write_text(json.dumps(self.cluster))
        fresh.replace(self.folder / "cluster.json")

    def note(self, line):
        with (self.folder / "calls").open("a") as calls:
            calls.write(f"{line}\n")

    def is_refused(self, namespace, is_starting):
        """
        Args:
            namespace: the namespace of the call.
            is_starting: whether it starts a Deployment.
        """
        space = self.cluster[namespace]
        if not space.get("refused") or not (is_starting or space.get("is_refusing")):
            return False
        space["refused"] -= 1
        space["is_refusing"] = space["refused"] > 0
        self.keep()
        print(space["refusal"], file=sys.stderr)
        return True

    def config(self, _args):
        token = self.folder / "token"
        if token.exists():
            with token.open() as shown:
                print(shown.read())
        return 0

    def get(self, args):
        if args.what[0] == "namespace":
            if (self.folder / "unreachable" / args.what[1]).exists():
                print("Unable to connect to the server", file=sys.stderr)
                return 1
            if args.what[1] in self.cluster:
                print(f"namespace/{args.what[1]}")
            elif (self.folder / "strict").exists():
                print("Error from server (Forbidden): no right", file=sys.stderr)
                return 1
            return 0
        if self.is_refused(args.namespace, is_starting=False):
            return 1
        space = self.cluster[args.namespace]
        is_engine = "instances" in space
        marks = {"labels": marks_of(space["engine"])} if is_engine else {}
        items = {
            "deployments": space["deployments"],
            "persistentvolumeclaims": [
                {"metadata": {"name": name, **marks}} for name in space["claims"]
            ],
            "pods": list(pods_of(space)),
        }[args.what[0]]
        chosen = [
            item
            for item in items
            if selected(item["metadata"].get("labels", {}), args.selector)
        ]
        print(json.dumps({"items": chosen}))
        return 0

    def patch(self, args):
        name = args.what[0].partition("/")[2]
        change = json.loads(args.patch)
        if self.is_refused(args.namespace, bool(change["spec"]["replicas"])):
            return 1
        (item,) = [
            item
            for item in self.cluster[args.namespace]["deployments"]
            if item["metadata"]["name"] == name
        ]
        item["spec"]["replicas"] = change["spec"]["replicas"]
        marks = item["metadata"].setdefault("annotations", {})
        for key, value in change["metadata"]["annotations"].items():
            if value is None:
                marks.pop(key, None)
            else:
                marks[key] = value
        self.keep()
        self.note(f"scale {args.namespace}/{name} {change['spec']['replicas']}")
        for database, login in self.cluster[args.namespace].get("taken", {}).items():
            (self.folder / "engine" / database / "owner").write_text(login)
        return 0

    def rollout(self, args):
        name = args.what[1].partition("/")[2]
        space = self.cluster[args.namespace]
        running = {pod["metadata"]["name"] for pod in pods_of(space)}
        return 0 if f"{name}-0" in running and name not in space.get("late", []) else 1

    def create(self, _args):
        job = json.load(sys.stdin)
        space = self.cluster[job["metadata"]["namespace"]]
        template = job["spec"]["template"]
        (volume,) = template["spec"]["volumes"]
        claim = volume["persistentVolumeClaim"]["claimName"]
        is_lost = claim in space.get("unmountable", [])
        condition = (
            {"type": "PodScheduled", "status": "False", "message": "no server fits"}
            if is_lost
            else {"type": "Ready", "status": "True"}
        )
        space["pods"] = [
            {
                "metadata": {"name": "helper-0", **template["metadata"]},
                "spec": template["spec"],
                "claim": claim,
                "status": {"conditions": [condition], "podIP": "192.0.2.7"},
            }
        ]
        self.keep()
        self.note(f"mount {job['metadata']['namespace']}/{claim}")
        return 0

    def delete(self, args):
        self.cluster[args.namespace]["pods"] = []
        self.keep()
        return 0

    def environment(self, namespace):
        is_engine = "instances" in self.cluster[namespace]
        return {
            **os.environ,
            "PATH": f"{ENGINE_TOOLS if is_engine else TOOLS}:{os.environ['PATH']}",
            "ENGINE": str(self.folder / "engine"),
            "CALLS": str(self.folder / "calls"),
            "STATEMENTS": str(STATEMENTS),
            "IS_ALONE": "",
            "DATABASE": str(self.folder / "databases" / namespace),
            "IS_SILENT": "yes" if self.cluster[namespace].get("silent") else "",
            "STUCK": "",
            "KIB": str(self.cluster[namespace].get("kib", "")),
            **dict.fromkeys(("POSTGRES_USER", "POSTGRES_DB"), "demo"),
            **dict.fromkeys(("MYSQL_ROOT_PASSWORD", "MYSQL_DATABASE"), "demo"),
        }

    def leave(self, command, environment, is_held):
        """
        Args:
            command: the program.
            environment: what the pod gives it.
            is_held: whether its input stays open without a byte.
        """
        with tempfile.TemporaryFile() as given:
            if not is_held:
                given.write(sys.stdin.buffer.read())
                given.seek(0)
            subprocess.Popen(
                ["bash", "-c", ALONE, *command],
                env={**environment, "IS_ALONE": "yes"},
                stdin=given,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        return 137

    def relay(self, command, environment):
        """
        Args:
            command: the program.
            environment: what the pod gives it.
        """
        with subprocess.Popen(
            command,
            env={**environment, "STUCK": str(self.folder / "dumping")},
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as call:
            sys.stdin.buffer.read()
            call.stdin.close()
            return call.wait()

    def exec(self, args, program):
        space = self.cluster[args.namespace]
        if "pause" in space:
            time.sleep(space["pause"])
        if args.what[0] == space.get("lost"):
            parts = space["instances"]
            space["instances"] = dict(zip(parts, reversed(parts.values()), strict=True))
            self.keep()
            print("unable to upgrade connection", file=sys.stderr)
            return 1
        (pod,) = [
            pod for pod in pods_of(space) if pod["metadata"]["name"] == args.what[0]
        ]
        volume = str(self.folder / "volumes" / args.namespace / pod.get("claim", ""))
        environment = self.environment(args.namespace)
        results = self.folder / "results"
        results.mkdir(exist_ok=True)
        places = {VOLUME: volume, RESULTS: str(results), program[0]: "bash"}
        command = [
            "bash",
            *(places.get(part, part) for part in program[1:]),
        ]
        mounts = f"{self.folder / 'volumes' / args.namespace}/"
        command = [
            mounts + part.removeprefix(MOUNTS) if part.startswith(MOUNTS) else part
            for part in command
        ]
        dying = space.get("dies_in", "")
        is_held = dying.startswith("swap/")
        if dying and text_of(dying) in command:
            return self.leave(command, environment, is_held)
        is_asked = text_of(TELL_RESULT) in command
        if dying and is_asked and not is_held:
            print("absent")
            return 0
        unanswered = space.get("unanswered")
        if unanswered and text_of(unanswered) in command:
            subprocess.run(
                command, env=environment, stdout=subprocess.DEVNULL, check=False
            )
            print("websocket: close 1006 (abnormal closure)", file=sys.stderr)
            return 1
        stuck = space.get("stuck_in")
        if stuck and text_of(stuck) in command:
            return self.relay(command, environment)
        if not space.get("cut") and not space.get("mute"):
            return subprocess.run(command, env=environment, check=False).returncode
        done = subprocess.run(
            command, env=environment, stdout=subprocess.PIPE, check=False
        )
        size = len(done.stdout)
        first = done.stdout.partition(b"\n")[0] if is_asked else b""
        lost = size - len(first) if space.get("mute") else space["cut"]
        sys.stdout.buffer.write(done.stdout[: size - lost if lost <= size else size])
        return done.returncode


def main():
    folder, *given = sys.argv[1:]
    program = given[given.index("--") + 1 :] if "--" in given else []
    parser = argparse.ArgumentParser()
    parser.add_argument("verb")
    parser.add_argument("what", nargs="*")
    parser.add_argument("--namespace")
    parser.add_argument("--selector", default="")
    parser.add_argument("--patch")
    parser.add_argument("--container")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--ignore-not-found", action="store_true")
    parser.add_argument("--raw", action="store_true")
    parser.add_argument("--minify", action="store_true")
    parser.add_argument("--type")
    parser.add_argument("--cascade")
    parser.add_argument("--timeout")
    parser.add_argument("-f", dest="file")
    parser.add_argument("-o", dest="output")
    args = parser.parse_intermixed_args(given[: len(given) - len(program)])
    kubectl = Kubectl(Path(folder))
    if args.verb == "exec":
        return kubectl.exec(args, program)
    return getattr(kubectl, args.verb)(args)


if __name__ == "__main__":
    sys.exit(main())
