#!/usr/bin/env python3
"""
Environment:
    ALERTS: the manager's alerts.json.
    DEPLOYED_CODE_PROOF: the throwaway checkout, also in the deployed code
        checkouts; empty skips the proof.
    DEPLOYED_CODE_SCRIPT: the deployed check.
    DEPLOYED_CODE_TAG: the journald tag the check logs under.
    DEPLOYED_CODE_MODIFIED_RULE, DEPLOYED_CODE_UNMERGED_RULE,
    DEPLOYED_CODE_UNVERIFIED_RULE, DEPLOYED_CODE_FAILED_RULE: the Wazuh rule
        ID each finding raises.
    RETRIES, SLEEP_SECONDS: polling for an alert.

Exit codes:
    0: every case passed, or no proof checkout is configured.
    1: a case failed; the reason is on stderr.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROOF_URL = "https://github.com/proof-org/core.git"  # nocheck: repository-declared, url -- a fake origin rewritten to a local bare repository through insteadOf, never fetched from GitHub
FORGE_URL = "https://127.0.0.1/proof-org/core.git"  # nocheck: repository-declared, url -- a fake origin rewritten to the local bare repository through insteadOf, never fetched
GIT_IDENTITY = (
    "-c",
    "user.name=proof",
    "-c",
    "user.email=proof@example.invalid",
    "-c",
    "commit.gpgsign=false",
)
POLL_SECONDS = 5


class ProofError(Exception):
    pass


def git(*args: str, cwd: Path | None = None) -> str:
    """
    Args:
        args: the git arguments, run with the proof identity.
        cwd: the working copy to run in.

    Returns:
        git's stripped stdout.
    """
    return subprocess.run(
        ["git", *GIT_IDENTITY, *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def stub_payload(path: str, unverified: str) -> tuple[int, dict]:
    """
    Args:
        path: the path of a GitHub, Gitea or GitLab API request of the deployed check.
        unverified: the commit the stub reports as unsigned.

    Returns:
        The HTTP status and JSON body.
    """
    if path.startswith("/fail/"):
        return 502, {"message": "Server Error"}
    if path.endswith("/signature"):
        if path.rsplit("/", 2)[-2] == unverified:
            return 404, {"message": "404 GPG Signature Not Found"}
        return 200, {"signature_type": "PGP", "verification_status": "verified"}
    sha = path.rsplit("/", 1)[-1]
    verified = sha != unverified
    return 200, {
        "sha": sha,
        "commit": {
            "verification": {
                "verified": verified,
                "reason": "valid" if verified else "unsigned",
            }
        },
    }


def start_stub(unverified: str) -> str:
    """
    Args:
        unverified: the commit the stub reports as unsigned.

    Returns:
        The base URL of the API stub, served on a free local port in a daemon thread.
    """

    class Stub(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            status, payload = stub_payload(self.path, unverified)
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


class Proof:
    """
    Attributes:
        proof: the throwaway checkout FIM watches.
        work: the scratch directory, outside FIM.
        file: the tracked file each case changes.
    """

    def __init__(self, env: dict[str, str], work: Path) -> None:
        self.env = env
        self.proof = Path(env["DEPLOYED_CODE_PROOF"])
        self.work = work
        self.origin = self.proof.parent / "origin.git"
        self.run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{os.getpid()}"
        self.file = f"proof-{self.run_id}.txt"
        self.timeout = int(env["RETRIES"]) * int(env["SLEEP_SECONDS"])
        self.token = work / "token"
        self.token.write_text("stub-token", encoding="utf-8")
        self.shas: dict[str, str] = {}
        self.outputs: dict[str, list[dict]] = {}

    def refuse_foreign_checkout(self) -> None:
        if not (self.proof / ".git").is_dir():
            return
        if git("config", "--get", "remote.origin.url", cwd=self.proof) != PROOF_URL:
            raise ProofError(
                f"{self.proof} is not the throwaway proof checkout; refusing to rebuild it"
            )

    def commit(self, src: Path, line: str, message: str) -> str:
        with (src / self.file).open("a", encoding="utf-8") as handle:
            handle.write(f"{line} {self.run_id}\n")
        git("add", self.file, cwd=src)
        git("commit", "--quiet", "-m", message, cwd=src)
        return git("rev-parse", "HEAD", cwd=src)

    def build_origin(self) -> None:
        shutil.rmtree(self.origin, ignore_errors=True)
        git("init", "--quiet", "--bare", "--initial-branch=main", str(self.origin))
        src = self.work / "src"
        git("init", "--quiet", "--initial-branch=main", str(src))
        self.shas["verified"] = self.commit(src, "base", "base")
        self.shas["unverified"] = self.commit(src, "second", "unsigned on main")
        git("switch", "--quiet", "-c", "feature", cwd=src)
        self.shas["feature"] = self.commit(src, "feature", "feature only")
        git("push", "--quiet", str(self.origin), "main", "feature", cwd=src)

    def reset_proof(self) -> None:
        if not self.proof.is_dir():
            raise ProofError(
                f"{self.proof} is missing; the agent role creates it before FIM starts"
            )
        if not (self.proof / ".git").is_dir():
            git("init", "--quiet", "--initial-branch=main", str(self.proof))
            git("remote", "add", "origin", PROOF_URL, cwd=self.proof)
        git("config", f"url.file://{self.origin}.insteadOf", PROOF_URL, cwd=self.proof)
        git(
            "fetch",
            "--quiet",
            "--force",
            "--prune",
            "origin",
            "+refs/heads/*:refs/remotes/origin/*",
            cwd=self.proof,
        )
        git("checkout", "--quiet", "--force", "--detach", "origin/main", cwd=self.proof)
        git("clean", "--quiet", "-ffdx", cwd=self.proof)

    def run_check(self, name: str, checkout: Path, provider: str, api: str) -> None:
        config = self.work / f"{name}.json"
        config.write_text(
            json.dumps(
                {
                    "checkouts": [{"path": str(checkout), "provider": provider}],
                    "deployed": [],
                    "providers": {
                        provider: {
                            "api_url": api,
                            "token_file": str(self.token),
                            "plain_http_host": "127.0.0.1",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        result = subprocess.run(
            [
                sys.executable,
                self.env["DEPLOYED_CODE_SCRIPT"],
                f"--config={config}",
                f"--tag={self.env['DEPLOYED_CODE_TAG']}",
                "--timeout=30",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise ProofError(f"the deployed code check exited non-zero for {name}")
        self.outputs[name] = [
            json.loads(line) for line in result.stdout.splitlines() if line
        ]

    def wait_fim(self) -> None:
        path = self.proof / self.file
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        deadline = time.time() + self.timeout
        while time.time() <= deadline:
            if any(
                alert.get("syscheck", {}).get("path") == str(path)
                and alert["syscheck"].get("event") == "modified"
                and alert["syscheck"].get("sha256_after") == sha
                for alert in read_alerts(self.env["ALERTS"], str(path))
            ):
                print(f"PASS: FIM reported the modified {path}")
                return
            time.sleep(POLL_SECONDS)
        raise ProofError(f"no FIM alert for the modified {path}")

    def check(self, name: str, sha_key: str, api: str) -> None:
        git("checkout", "--quiet", "--detach", self.shas[sha_key], cwd=self.proof)
        if name == "modified":
            with (self.proof / self.file).open("a", encoding="utf-8") as handle:
                handle.write(f"tampered {self.run_id}\n")
        self.run_check(name, self.proof, "github", api)
        if name == "modified":
            self.wait_fim()
            git("checkout", "--quiet", "--", self.file, cwd=self.proof)

    def check_forges(self, stub: str) -> None:
        forge = self.work / "forge"
        git("clone", "--quiet", str(self.origin), str(forge))
        git("remote", "set-url", "origin", FORGE_URL, cwd=forge)
        git("config", f"url.file://{self.origin}.insteadOf", FORGE_URL, cwd=forge)
        unverified = self.shas["unverified"]
        for provider in ("gitea", "gitlab"):
            for case, expected in (
                ("verified", []),
                ("unverified", [("unverified", unverified)]),
            ):
                git("checkout", "--quiet", "--detach", self.shas[case], cwd=forge)
                name = f"{provider}-{case}"
                self.run_check(name, forge, provider, stub)
                if findings(self.outputs[name]) != expected:
                    raise ProofError(f"{provider} {case}: {self.outputs[name]}")
                print(
                    f"PASS: deployed code check {provider} {case}: {describe([k for k, _ in expected])}"
                )

    def expected(self) -> dict[str, list[tuple[str, str, str]]]:
        verified = self.shas["verified"]
        return {
            "clean": [],
            "modified": [
                ("modified", verified, self.env["DEPLOYED_CODE_MODIFIED_RULE"])
            ],
            "unmerged": [
                (
                    "unmerged",
                    self.shas["feature"],
                    self.env["DEPLOYED_CODE_UNMERGED_RULE"],
                )
            ],
            "unverified": [
                (
                    "unverified",
                    self.shas["unverified"],
                    self.env["DEPLOYED_CODE_UNVERIFIED_RULE"],
                )
            ],
            "failed": [("error", verified, self.env["DEPLOYED_CODE_FAILED_RULE"])],
        }

    def wanted_alerts(self) -> list[tuple[str, dict]]:
        wanted = []
        for case, kinds in self.expected().items():
            events = self.outputs[case][:-1]
            if findings(self.outputs[case]) != sorted(
                (kind, sha) for kind, sha, _ in kinds
            ):
                raise ProofError(f"{case}: {events}")
            if case == "failed" and events[0].get("dc_check") != "verification":
                raise ProofError(f"failed: {events}")
            print(
                f"PASS: deployed code check {case}: {describe([kind for kind, _, _ in kinds])}"
            )
            wanted += [
                (rule, event) for (_, _, rule), event in zip(kinds, events, strict=True)
            ]
        return wanted

    def poll_alerts(self, wanted: list[tuple[str, dict]]) -> tuple[list, list]:
        deadline = time.time() + self.timeout
        while True:
            found = check_alerts(self.env["ALERTS"], str(self.proof))
            missing = [item for item in wanted if item not in found]
            if not missing or time.time() > deadline:
                return found, missing
            time.sleep(POLL_SECONDS)

    def wait_alerts(self, wanted: list[tuple[str, dict]]) -> None:
        found, missing = self.poll_alerts(wanted)
        stray = [
            event
            for _, event in found
            if event.get("dc_commit") == self.shas["verified"]
            and event.get("dc_kind") not in ("modified", "error")
        ]
        if stray:
            raise ProofError(f"the clean, verified commit raised alerts: {stray}")
        if missing:
            raise ProofError(f"no alert for: {missing}")
        for rule, event in wanted:
            print(f"PASS: rule {rule} for {event['dc_kind']} {event['dc_commit'][:12]}")

    def run(self) -> None:
        self.refuse_foreign_checkout()
        self.build_origin()
        self.reset_proof()
        stub = start_stub(self.shas["unverified"])
        self.check("clean", "verified", stub)
        self.check("modified", "verified", stub)
        self.check("unmerged", "feature", stub)
        self.check("unverified", "unverified", stub)
        self.check("failed", "verified", f"{stub}/fail")
        git("checkout", "--quiet", "--detach", self.shas["verified"], cwd=self.proof)
        self.check_forges(stub)
        self.wait_alerts(self.wanted_alerts())


def describe(kinds: list[str]) -> str:
    """
    Args:
        kinds: the finding kinds a case expects.

    Returns:
        The kinds as a list, or ``no finding`` when there is none.
    """
    if kinds:
        return str(kinds)
    return "no finding"


def findings(events: list[dict]) -> list[tuple[str, str | None]]:
    """
    Args:
        events: the JSON lines the deployed check printed; the last is its summary.

    Returns:
        The sorted (kind, commit) pairs of the run, without its summary line.
    """
    return sorted((event["dc_kind"], event.get("dc_commit")) for event in events[:-1])


def read_alerts(alerts: str, needle: str) -> list[dict]:
    """
    Args:
        alerts: the manager's alerts.json.
        needle: a substring the raw alert line must contain.

    Returns:
        The parsed alerts whose raw line mentions needle. A last line without
        its newline is still being written by the manager and waits for the
        next poll.

    Raises:
        ProofError: a complete line that mentions needle is not JSON.
    """
    parsed = []
    with Path(alerts).open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            if needle not in line or not line.endswith("\n"):
                continue
            try:
                parsed.append(json.loads(line))
            except ValueError as error:
                raise ProofError(
                    f"{alerts} holds an unparsable alert line: {error}"
                ) from error
    return parsed


def check_alerts(alerts: str, proof: str) -> list[tuple[str, dict]]:
    """
    Args:
        alerts: the manager's alerts.json.
        proof: the proof checkout's path.

    Returns:
        (rule ID, deployed check event) for every alert about the proof
        checkout whose full_log carries a JSON event; any other alert about it
        is reported on stderr.
    """
    found = []
    for alert in read_alerts(alerts, proof):
        full_log = alert.get("full_log", "")
        if "{" not in full_log:
            continue
        try:
            event = json.loads(full_log[full_log.index("{") :])
        except ValueError as error:
            print(
                f"WARN: skipped alert {alert['rule']['id']} without a JSON event: {error}",
                file=sys.stderr,
            )
            continue
        found.append((alert["rule"]["id"], event))
    return found


def main() -> int:
    if not os.environ.get("DEPLOYED_CODE_PROOF"):
        print("SKIP: no deployed code proof checkout configured")
        return 0
    with tempfile.TemporaryDirectory() as work:
        try:
            Proof(dict(os.environ), Path(work)).run()
        except (ProofError, subprocess.CalledProcessError) as error:
            print(f"FAIL: {error}", file=sys.stderr)
            return 1
    print("PASS: deployed code check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
