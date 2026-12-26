# covers: roles/web-app-checkmk/files/shell/logs-to-stdout.sh roles/web-app-checkmk/files/apache/* roles/web-app-checkmk/meta/volumes.yml roles/web-app-checkmk/tasks/utils/stack/* roles/web-app-checkmk/vars/main.yml
import os
import re
import select
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.plugins.filter.core import path_join
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-checkmk"
HOOK_DIR = "docker-entrypoint.d/pre-start"
LOGS = ("apache/access_log", "apache/error_log", "security.log", "web.log")
REQUEST = {
    "X-Real-IP": "203.0.113.7",
    "Referer": "https://a.example/b?c=PLANTED",
    "Cookie": "auth_cmk=PLANTED",
    "Authorization": "Bearer PLANTED",
    "a": "172.18.0.2",
    "u": "-",
    "t": "[now]",
    "Request_Method": "GET",
    "Request_URI": "/cmk/",
    "m": "GET",
    "U": "/cmk/",
    "q": "?c=PLANTED",
    "H": "HTTP/1.1",
    "r": "GET /cmk/?c=PLANTED HTTP/1.1",
    "s": "200",
    "b": "12",
    "D": "34",
    "l": "error",
    "P": "7",
    "F": "mod_wsgi.c(1)",
    "E": "-",
    "M": "AH00001: failed",
}
APACHE_LINE_LIMIT = 8190
NOGROUP = 65534
PIPE_WRITE_LIMIT = 4096


def lookup(kind, *args):
    """
    Args:
        kind: name of the lookup plugin, ``path_absolute`` or ``container``.
        args: arguments of the lookup.

    Returns:
        The file in the checkout, or a host path that names the lookup.
    """
    if kind == "path_absolute":
        return str(PROJECT_ROOT / args[0])
    return "/" + "/".join((kind, *args))


def render(text):
    """
    Args:
        text: template of the role.

    Returns:
        The text with the lookups above in place.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
        keep_trailing_newline=True,
    )
    environment.filters["path_join"] = path_join
    return environment.from_string(text).render(application_id=ROLE.name, lookup=lookup)


def container_files():
    """
    Returns:
        Path in the container mapped to the text of each staged file and to the
        mode it has under compose and under swarm alike.
    """
    configs = {
        render(volume["source"]): volume
        for volume in load_yaml_any(ROLE / ROLE_FILE_META_VOLUMES).values()
        if volume["type"] == "config"
    }
    variables = load_yaml_any(ROLE / ROLE_FILE_VARS_MAIN)
    (task,) = load_yaml_any(ROLE / "tasks/utils/stack/stage.yml")
    files = {}
    for entry in task["vars"]["role_templates"]:
        volume = configs[render(variables[entry["dest"].strip("{} ")])]
        (mount,) = volume["mounts"]
        files[mount["target"]] = (
            render(read_text(render(entry["src"]))),
            int(entry["mode"], 8) & int(volume["mode"], 8),
        )
    return files


def fill(form, fields):
    """
    Args:
        form: log format of Apache.
        fields: value of each field, by its name in braces or by its letter.

    Returns:
        The log line.
    """
    return re.sub(
        r"%[-<>0-9]*(?:\{([^}]+)\}[A-Za-z]|([A-Za-z]))",
        lambda m: fields[m[1] or m[2]],
        form.replace('\\"', '"'),
    )


def access_line(config, request):
    """
    Args:
        config: text of the Apache snippet.
        request: value of each field of the request.

    Returns:
        The line its ``combined`` format gives for the request, each byte
        outside of ASCII written as four characters like Apache does.
    """
    fields = dict(request)
    for source, regex, name in re.findall(
        r'^SetEnvIf (\S+) "(.+)" (\w+)=\$1$', config, re.MULTILINE
    ):
        found = re.match(regex, request[source])
        fields[name] = found[1] if found else "-"
    form = re.search(r'^LogFormat "(.*)" combined$', config, re.MULTILINE).group(1)
    return re.sub(r"[^ -~]", lambda m: f"\\x{ord(m[0]):02x}", fill(form, fields))


class TestCheckmkLogsToStdout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = self.root / "omd/sites/probe"
        (self.root / "tmp").mkdir()
        (self.site / "etc/apache/conf.d").mkdir(parents=True)
        (self.site / "var/log/apache").mkdir(parents=True)
        for target, (text, mode) in container_files().items():
            file = Path(f"{self.root}{target}")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(
                re.sub(r'(?<=[\s"=])/(?=(tmp|omd|etc)/)', f"{self.root}/", text)
            )
            file.chmod(mode)

    def start(self):
        """
        Returns:
            The finished hook, whose stdout stays open for the site logs.
        """
        (hook,) = (
            file
            for file in (self.root / HOOK_DIR).iterdir()
            if file.stat().st_mode & 0o100
        )
        process = subprocess.Popen(
            [str(hook)],
            env={**os.environ, "CMK_SITE_ID": self.site.name},
            stdout=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.addCleanup(process.stdout.close)
        self.addCleanup(os.killpg, process.pid, signal.SIGKILL)
        self.assertEqual(process.wait(timeout=30), 0)
        return process

    def assert_logs_arrive(self, hook):
        for name in LOGS:
            with self.subTest(log=name):
                pipe = os.open(
                    self.site / "var/log" / name, os.O_WRONLY | os.O_NONBLOCK
                )
                with os.fdopen(pipe, "wb", buffering=0) as log:
                    log.write(f"line of {name}\n".encode())
                ready, _, _ = select.select([hook.stdout], [], [], 10)
                self.assertEqual(
                    [stream.readline() for stream in ready], [f"line of {name}\n"]
                )

    def apache_config(self):
        """
        Returns:
            The text of the one snippet the Apache of the site includes.
        """
        self.start()
        (snippet,) = (self.site / "etc/apache/conf.d").glob("*.conf")
        return snippet.read_text()  # nocheck: cache-read tempdir

    def test_the_site_logs_arrive_on_stdout_and_leave_no_second_copy(self):
        (self.site / "var/log/web.log").write_text("line of an older version\n")
        (self.site / "var/log/web.log.old").write_text("line of the oldest version\n")
        self.assert_logs_arrive(self.start())
        logs = (self.site / "var/log").rglob("*")  # nocheck: project-walk tempdir
        self.assertEqual(
            sorted(
                path.read_text()  # nocheck: cache-read tempdir
                for path in logs
                if path.is_file()
            ),
            ["line of an older version\n", "line of the oldest version\n"],
        )

    def test_the_logs_arrive_again_after_a_restart(self):
        self.start()
        self.assert_logs_arrive(self.start())

    def test_the_logs_arrive_again_after_the_forwarder_died(self):
        hook = self.start()
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                text = stat.read_text()  # nocheck: cache-read procfs
            except OSError:
                continue
            name, _, rest = text.partition("(")[2].rpartition(")")
            if name == "cat" and int(rest.split()[2]) == hook.pid:
                forwarder = os.pidfd_open(int(stat.parent.name))
                self.addCleanup(os.close, forwarder)
                break
        else:
            self.fail("the hook started no forwarder")
        signal.pidfd_send_signal(forwarder, signal.SIGKILL)
        self.assertEqual(select.select([forwarder], [], [], 10)[0], [forwarder])
        self.assert_logs_arrive(hook)

    def test_only_the_group_of_the_site_may_write_beside_the_owner(self):
        own = [gid for gid in os.getgroups() if gid != NOGROUP]
        group = NOGROUP if os.geteuid() == 0 else [*own, os.getegid()][0]
        os.chown(self.site, -1, group)
        self.start()
        pipe = (self.site / "var/log/web.log").stat()
        self.assertEqual((pipe.st_gid, pipe.st_mode & 0o022), (group, 0o020))

    def test_an_old_log_never_leaves_the_log_folder(self):
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (self.site / "var/log/web.log").write_text("line of an older version\n")
        (self.site / "var/log/web.log.old").symlink_to(elsewhere)
        self.start()
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_the_access_line_names_the_request_without_its_secrets(self):
        self.assertEqual(
            access_line(self.apache_config(), {**REQUEST, "u": "PLANTED"}),
            '203.0.113.7 - - [now] "GET /cmk/ HTTP/1.1" 200 12 '
            '"https://a.example/b" "172.18.0.2" 34',
        )

    def test_an_error_line_adds_no_header_to_the_message(self):
        form = re.search(r'^ErrorLogFormat "(.*)"$', self.apache_config(), re.MULTILINE)
        line = fill(form.group(1), REQUEST)
        self.assertIn(REQUEST["M"], line)
        self.assertNotIn("PLANTED", line)

    def test_the_longest_request_stays_one_line(self):
        longest = "\xff" * APACHE_LINE_LIMIT
        line = access_line(
            self.apache_config(),
            {
                **REQUEST,
                **dict.fromkeys(
                    ("X-Real-IP", "Request_Method", "Request_URI", "Referer"),
                    longest,
                ),
                "m": longest,
                "u": longest,
                "U": longest,
            },
        )
        self.assertLess(len(line), PIPE_WRITE_LIMIT)


if __name__ == "__main__":
    unittest.main()
