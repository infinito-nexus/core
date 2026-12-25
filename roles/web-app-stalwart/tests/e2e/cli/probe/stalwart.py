#!/usr/bin/env python3
"""Inspect a deployed Stalwart as its recovery administrator.

    stalwart.py message <address> <mailbox> <subject> <flags> <epoch>
    stalwart.py absent account|domain <name>
    stalwart.py routing
    stalwart.py recovery

Args:
    message: exit 0 when <address> holds exactly one <subject> in <mailbox>, carrying
        every flag of the comma list <flags> ('-' for none) and, unless <epoch> is '-',
        that internal date.
    absent: exit 0 when Stalwart knows no such account address or domain.
    routing: send through every alias and forward of STALWART_ALIASES_JSON and
        STALWART_FORWARDS_JSON and wait until each destination got its copy. An
        alias destination outside MAIL_DOMAIN counts once Stalwart queued this
        run's copy for it or the bounce naming it and the subject reaches the
        sender. A forward destination outside MAIL_DOMAIN counts once the
        account's active Sieve script redirects a copy to it: Stalwart sends no
        bounce for a message a Sieve script generated. A forward probe is
        submitted authenticated as NO_REPLY_EMAIL. A transport error while
        sending or polling counts as not yet, within the same poll budget. When
        a copy to an outside destination is missing, the queue entries and the
        delivery reports that name this destination go to stderr.
    recovery: point the Keycloak directory at an issuer that does not exist and
        reload the settings until Stalwart offers its own sign-in page, as after a
        start without Keycloak. Then put the issuer back without a reload and wait
        until the health check of the container brings Keycloak back.

Environment: STALWART_ADMIN_USER, STALWART_ADMIN_PASSWORD, STALWART_CONTAINER (the
local container that runs the JMAP call), STALWART_JMAP_URL (the JMAP endpoint inside
that container), MAIL_DOMAIN, for recovery STALWART_OIDC_ISSUER (empty
without SSO) and, for routing, ADMIN_EMAIL, STALWART_ALIASES_JSON,
STALWART_FORWARDS_JSON and, when forwards are declared, NO_REPLY_EMAIL and
NO_REPLY_SMTP_PASSWORD.
"""

from __future__ import annotations

import contextlib
import email.utils
import imaplib
import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

HOST = "127.0.0.1"
IMAPS_PORT = 993
SMTP_PORT = 25
SMTPS_PORT = 465
TIMEOUT = 60
MAILBOXES = ("INBOX", "Junk Mail")
POLL_ATTEMPTS = 36
POLL_DELAY = 5
ADMIN_USING = ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"]
SIEVE_USING = ["urn:ietf:params:jmap:core", "urn:ietf:params:jmap:sieve"]
BLOB_USING = ["urn:ietf:params:jmap:core", "urn:ietf:params:jmap:blob"]
TRANSIENT_ERRORS = (
    OSError,
    imaplib.IMAP4.error,
    smtplib.SMTPException,
    subprocess.SubprocessError,
)
_FLAGS = re.compile(rb"FLAGS \(([^)]*)\)")


def env(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise SystemExit(f"missing {name}")
    return value


def describe(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def domain_of(address: str) -> str:
    return address.rpartition("@")[2]


def local_tls() -> ssl.SSLContext:
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def login(address: str) -> imaplib.IMAP4_SSL:
    imap = imaplib.IMAP4_SSL(HOST, IMAPS_PORT, ssl_context=local_tls(), timeout=TIMEOUT)
    imap._encoding = "utf-8"
    imap.login(
        f'"{address}%{env("STALWART_ADMIN_USER")}"', env("STALWART_ADMIN_PASSWORD")
    )
    return imap


@contextlib.contextmanager
def session(address: str) -> Iterator[imaplib.IMAP4]:
    imap = login(address)
    try:
        yield imap
    finally:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            imap.logout()


def matching(imap: imaplib.IMAP4, mailbox: str, subject: str) -> list[bytes]:
    typ, _ = imap.select(f'"{mailbox}"', readonly=True)
    if typ != "OK":
        return []
    typ, data = imap.search(None, "ALL")
    numbers = (data[0] or b"").split() if typ == "OK" and data else []
    found: list[bytes] = []
    for number in numbers:
        typ, parts = imap.fetch(
            number, "(FLAGS INTERNALDATE BODY.PEEK[HEADER.FIELDS (SUBJECT)])"
        )
        found.extend(
            part[0]
            for part in parts or []
            if isinstance(part, tuple) and subject.encode() in part[1]
        )
    return found


def message(address: str, mailbox: str, subject: str, flags: str, epoch: str) -> int:
    with session(address) as imap:
        hits = matching(imap, mailbox, subject)
    if len(hits) != 1:
        print(
            f"{address}/{mailbox}: {len(hits)} messages titled {subject}",
            file=sys.stderr,
        )
        return 1
    flag_match = _FLAGS.search(hits[0])
    seen = set(flag_match.group(1).decode().split()) if flag_match else set()
    wanted = set() if flags == "-" else set(flags.split(","))
    if not wanted <= seen:
        print(
            f"{subject}: flags {sorted(seen)} lack {sorted(wanted - seen)}",
            file=sys.stderr,
        )
        return 1
    if epoch == "-":
        return 0
    stamp = imaplib.Internaldate2tuple(hits[0])
    if stamp is None or int(time.mktime(stamp)) != int(epoch):
        print(f"{subject}: internal date {stamp} is not {epoch}", file=sys.stderr)
        return 1
    return 0


def http(path: str, payload: dict | None, act_as: str) -> dict:
    login = (
        f"{act_as}%{env('STALWART_ADMIN_USER')}"
        if act_as
        else env("STALWART_ADMIN_USER")
    )
    config = [
        "user = "
        + json.dumps(f"{login}:{env('STALWART_ADMIN_PASSWORD')}", ensure_ascii=False)
    ]
    if payload is not None:
        config.append(
            "data-binary = " + json.dumps(json.dumps(payload), ensure_ascii=False)
        )
    result = subprocess.run(
        [
            "container",
            "exec",
            "-i",
            env("STALWART_CONTAINER"),
            "curl",
            "-sS",
            "-f",
            "--connect-timeout",
            "5",
            "--max-time",
            str(TIMEOUT),
            "-K",
            "-",
            "-H",
            "Content-Type: application/json",
            env("STALWART_JMAP_URL") + path,
        ],
        input="\n".join(config) + "\n",
        capture_output=True,
        text=True,
        timeout=TIMEOUT + 30,
        check=False,
    )
    if result.returncode != 0:
        raise OSError(f"curl exited {result.returncode}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def call(using: list[str], method: str, arguments: dict, act_as: str) -> dict:
    body = http(
        "", {"using": using, "methodCalls": [[method, arguments, "c0"]]}, act_as
    )
    return body["methodResponses"][0][1]


def jmap(method: str) -> list[dict]:
    return call(ADMIN_USING, method, {"ids": None}, "")["list"]


def active_sieve(address: str) -> str:
    account = http("session", None, address)["primaryAccounts"][SIEVE_USING[1]]
    scripts = call(
        SIEVE_USING, "SieveScript/get", {"accountId": account, "ids": None}, address
    )["list"]
    active = [s["blobId"] for s in scripts if s.get("isActive")]
    if not active:
        return ""
    blobs = call(
        BLOB_USING,
        "Blob/get",
        {"accountId": account, "ids": active, "properties": ["data:asText"]},
        address,
    )
    return blobs["list"][0].get("data:asText", "")


def absent(kind: str, name: str) -> int:
    domains = {d["id"]: d["name"].lower() for d in jmap("x:Domain/get")}
    if kind == "domain":
        known = set(domains.values())
    else:
        known = {
            f"{a['name']}@{domains.get(a.get('domainId'), '')}".lower()
            for a in jmap("x:Account/get")
        }
    if name.lower() in known:
        print(f"{kind} {name} exists in Stalwart", file=sys.stderr)
        return 1
    return 0


def connect(password: str) -> smtplib.SMTP:
    if not password:
        return smtplib.SMTP(HOST, SMTP_PORT, timeout=TIMEOUT)
    return smtplib.SMTP_SSL(HOST, SMTPS_PORT, timeout=TIMEOUT, context=local_tls())


def send(sender: str, recipient: str, subject: str, password: str = "") -> None:
    """
    Args:
        sender: envelope and From address.
        recipient: the only envelope recipient.
        subject: subject that identifies the probe.
        password: '' sends unauthenticated on SMTP_PORT; otherwise the message
            is submitted on SMTPS_PORT after logging in as ``sender``.
    """
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = sender, recipient, subject
    mail["Date"] = email.utils.formatdate()
    mail["Message-ID"] = email.utils.make_msgid(domain=domain_of(sender))
    mail.set_content(f"routing probe {subject}")
    for attempt in range(1, POLL_ATTEMPTS + 1):
        try:
            with connect(password) as smtp:
                if password:
                    smtp.login(sender, password)
                smtp.send_message(mail, from_addr=sender, to_addrs=[recipient])
            break
        except TRANSIENT_ERRORS as error:
            if attempt == POLL_ATTEMPTS:
                raise
            print(
                f"retry: {subject} -> {recipient}: {describe(error)}", file=sys.stderr
            )
            time.sleep(POLL_DELAY)
    print(f"sent: {subject} -> {recipient}")


def since_yesterday() -> str:
    return imaplib.Time2Internaldate(datetime.now(UTC) - timedelta(days=1))[1:12]


def received(address: str, subject: str) -> bool:
    with session(address) as imap:
        return any(matching(imap, mailbox, subject) for mailbox in MAILBOXES)


def recent_mail(address: str) -> Iterator[bytes]:
    with session(address) as imap:
        for mailbox in MAILBOXES:
            typ, _ = imap.select(f'"{mailbox}"', readonly=True)
            if typ != "OK":
                continue
            typ, data = imap.search(None, "SINCE", since_yesterday())
            for number in (data[0] or b"").split() if typ == "OK" and data else []:
                typ, parts = imap.fetch(number, "(BODY.PEEK[])")
                yield from (part[1] for part in parts or [] if isinstance(part, tuple))


def names(text: str, address: str) -> bool:
    pattern = rf"(?<![\w.+-]){re.escape(address)}(?![\w-]|\.\w)"
    return re.search(pattern, text) is not None


def bounced(address: str, destination: str, subject: str) -> bool:
    with contextlib.closing(recent_mail(address)) as mails:
        return any(
            names(mail.decode(errors="replace"), destination)
            and subject.encode() in mail
            for mail in mails
        )


def queued(destination: str, since: float) -> bool:
    return any(
        names(json.dumps(item.get("recipients")), destination)
        and datetime.fromisoformat(item["createdAt"]).timestamp() >= since
        for item in jmap("x:QueuedMessage/get")
    )


def outbound_state(address: str, destination: str) -> str:
    """
    Args:
        address: the mailbox a bounce would reach.
        destination: the outside address whose copy is missing.

    Returns:
        the number of messages in the queue, one line per queued message for
        the destination with its recipients' state, and one per recent delivery
        report of the mailbox that names the destination with its subject.
    """
    queue = jmap("x:QueuedMessage/get")
    waiting = [
        f"queued {item['createdAt']}: {recipients}"
        for item in queue
        if names(recipients := json.dumps(item.get("recipients")), destination)
    ]
    reports = [
        f"delivery report: {message['Subject']}"
        for mail in recent_mail(address)
        if names(mail.decode(errors="replace"), destination)
        and (message := email.message_from_bytes(mail)).get_param("report-type")
        == "delivery-status"
    ]
    return "\n".join(
        [f"{destination}: {len(queue)} messages in the queue", *waiting, *reports]
    )


def wait_for(description: str, probe) -> bool:
    last_error = ""
    for _ in range(POLL_ATTEMPTS):
        try:
            if probe():
                print(f"ok: {description}")
                return True
        except TRANSIENT_ERRORS as error:
            last_error = describe(error)
        time.sleep(POLL_DELAY)
    suffix = f" (last error: {last_error})" if last_error else ""
    print(f"FAIL: {description}{suffix}", file=sys.stderr)
    return False


def routing() -> int:
    aliases = json.loads(env("STALWART_ALIASES_JSON"))
    forwards = json.loads(env("STALWART_FORWARDS_JSON"))
    if not aliases and not forwards:
        print("SKIP: no aliases or forwards declared")
        return 0
    domain, sender, run_id = env("MAIL_DOMAIN"), env("ADMIN_EMAIL"), int(time.time())
    cases: list[tuple[str, str, list[str], bool]] = []
    for index, alias in enumerate(aliases):
        recipient = (
            alias["address"] if alias["local"] else f"nobody-{run_id}{alias['address']}"
        )
        subject = f"infinito-alias-{run_id}-{index}"
        cases.append((subject, recipient, alias["destinations"], False))
    for index, forward in enumerate(forwards):
        destinations = [forward["address"], *forward["destinations"]]
        subject = f"infinito-forward-{run_id}-{index}"
        cases.append((subject, forward["address"], destinations, True))
    submitter, password = (
        (env("NO_REPLY_EMAIL"), env("NO_REPLY_SMTP_PASSWORD")) if forwards else ("", "")
    )
    started = time.time() - POLL_DELAY
    for subject, recipient, _, forwarded in cases:
        if forwarded:
            send(submitter, recipient, subject, password)
        else:
            send(sender, recipient, subject)
    results, missing = [], []
    for subject, recipient, destinations, forwarded in cases:
        for destination in destinations:
            if domain_of(destination) == domain:
                results.append(
                    wait_for(
                        f"{subject} ({recipient}) reached {destination}",
                        lambda d=destination, s=subject: received(d, s),
                    )
                )
            elif forwarded:
                results.append(
                    wait_for(
                        f"{recipient}'s active Sieve script redirects a copy to {destination}",
                        lambda d=destination, r=recipient: (
                            f'redirect :copy "{d}";' in active_sieve(r)
                        ),
                    )
                )
            else:
                left = wait_for(
                    f"{subject} ({recipient}) left for {destination}",
                    lambda d=destination, s=subject: (
                        queued(d, started) or bounced(sender, d, s)
                    ),
                )
                results.append(left)
                if not left:
                    missing.append(destination)
    for destination in missing:
        try:
            print(outbound_state(sender, destination), file=sys.stderr)
        except TRANSIENT_ERRORS as error:
            print(f"{destination}: no evidence, {describe(error)}", file=sys.stderr)
    return 0 if all(results) else 1


def own_page() -> bool:
    answer = http(f"../api/discover/recovery@{env('MAIL_DOMAIN')}", None, "")
    return answer["authorization_endpoint"] == "/login"


def recovery() -> int:
    issuer = os.environ["STALWART_OIDC_ISSUER"]
    if not issuer:
        print("SKIP: Stalwart signs nobody in through Keycloak")
        return 0
    directory = next(
        d["id"] for d in jmap("x:Directory/get") if d.get("issuerUrl") == issuer
    )

    def point_at(url: str) -> bool:
        change = {"update": {directory: {"issuerUrl": url}}}
        answer = call(ADMIN_USING, "x:Directory/set", change, "")
        return directory in (answer.get("updated") or {})

    def fall_back() -> bool:
        call(
            ADMIN_USING,
            "x:Action/set",
            {"create": {"a": {"@type": "ReloadSettings"}}},
            "",
        )
        return own_page()

    try:
        lost = wait_for(
            "the directory names an issuer that does not exist",
            lambda: point_at(f"{issuer}/gone"),
        ) and wait_for("Stalwart offers its own sign-in page", fall_back)
    finally:
        restored = wait_for(
            "the directory names Keycloak again", lambda: point_at(issuer)
        )
    healed = restored and wait_for(
        "the health check brought the sign-in through Keycloak back",
        lambda: not own_page(),
    )
    return 0 if lost and healed else 1


def main(argv: list[str]) -> int:
    action, args = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    if action == "message" and len(args) == 5:
        return message(*args)
    if action == "absent" and len(args) == 2 and args[0] in ("account", "domain"):
        return absent(*args)
    if action == "routing" and not args:
        return routing()
    if action == "recovery" and not args:
        return recovery()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
