# covers: roles/web-app-xwiki/files/Dockerfile
import re
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from jinja2 import Template

from utils.cache.files import PROJECT_ROOT, read_text

DOCKERFILE = PROJECT_ROOT / "roles/web-app-xwiki/files/Dockerfile"
SERVER_XML = "/usr/local/tomcat/conf/server.xml"
WEB_XML = "/usr/local/tomcat/conf/web.xml"
JULI = "/usr/local/tomcat/conf/logging.properties"
LOGBACK = "/usr/local/tomcat/webapps/ROOT/WEB-INF/classes/logback.xml"
STOCK = {
    SERVER_XML: """<Server><Service><Engine><Host>
        <Valve className="org.apache.catalina.valves.AccessLogValve" directory="logs"
               prefix="localhost_access_log" suffix=".txt"
               pattern="%h %l %u %t &quot;%r&quot; %s %b" />
</Host></Engine></Service></Server>
""",
    WEB_XML: """<web-app>
    <session-config>
        <session-timeout>30</session-timeout>
    </session-config>
</web-app>
""",
    JULI: """handlers = 1catalina.org.apache.juli.AsyncFileHandler, 2localhost.org.apache.juli.AsyncFileHandler, java.util.logging.ConsoleHandler
.handlers = 1catalina.org.apache.juli.AsyncFileHandler, java.util.logging.ConsoleHandler
org.apache.catalina.core.ContainerBase.[Catalina].[localhost].handlers = 2localhost.org.apache.juli.AsyncFileHandler
""",
    LOGBACK: """<configuration>
  <appender name="filelog" class="ch.qos.logback.core.rolling.RollingFileAppender">
    <file>/usr/local/xwiki/data/logs/xwiki.log</file>
    <encoder>
      <pattern>%d [%t] %-5p - %m %n</pattern>
    </encoder>
  </appender>
  <appender name="stdout" class="ch.qos.logback.core.ConsoleAppender">
    <Target>System.out</Target>
    <encoder>
      <pattern>%d [%t] %-5p - %m %n</pattern>
    </encoder>
  </appender>
  <root level="warn">
    <appender-ref ref="stdout"/>
    <appender-ref ref="filelog"/>
  </root>
</configuration>
""",
}

REQUEST = {
    "X-Real-IP": "203.0.113.7",
    "Referer": "https://a.example/b?c=PLANTED",
    "Cookie": "JSESSIONID=PLANTED",
    "Authorization": "Bearer PLANTED",
    "a": "172.18.0.2",
    "u": "-",
    "t": "[now]",
    "m": "POST",
    "U": "/bin/view",
    "q": "?token=PLANTED",
    "H": "HTTP/1.1",
    "r": "POST /bin/view?token=PLANTED HTTP/1.1",
    "s": "403",
    "b": "512",
}
DOCKER_LINE_LIMIT = 16384
BYTES_PER_CHARACTER = 4


def build_steps():
    """
    Returns:
        The command of every RUN step of the rendered file that edits a file,
        continuation lines joined.
    """
    dockerfile = Template(read_text(str(DOCKERFILE)), autoescape=True).render()
    return [
        line.removeprefix("RUN ")
        for line in dockerfile.replace("\\\n", "").splitlines()
        if line.startswith("RUN ") and "sed -i" in line
    ]


class TestXWikiLogsToStdout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def build(self, stock):
        """
        Args:
            stock: image path mapped to the text of the stock file.

        Returns:
            The exit codes of the build steps.
        """
        for path, text in stock.items():
            target = Path(f"{self.root}{path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        return {
            subprocess.run(
                ["sh", "-c", re.sub(r"(?<=\s)/usr/", f"{self.root}/usr/", step)],
                check=False,
            ).returncode
            for step in build_steps()
        }

    def built(self, path):
        """
        Args:
            path: image path of a file the build steps edited.

        Returns:
            The text of the file after a successful build.
        """
        self.assertEqual(self.build(STOCK), {0})
        return Path(f"{self.root}{path}").read_text()  # nocheck: cache-read tempdir

    def built_xml(self, path):
        """
        Args:
            path: image path of an XML file the build steps edited.

        Returns:
            The root element of the file after a successful build.
        """
        return ET.fromstring(self.built(path))  # noqa: S314 - parses the stand-ins above, no untrusted input

    def test_the_access_log_is_written_to_stdout(self):
        valve = self.built_xml(SERVER_XML).find(".//Valve")
        date = "" if valve.get("rotatable") == "false" else ".2026-01-01"
        name = f"{valve.get('prefix')}{date}{valve.get('suffix', '')}"
        self.assertEqual(Path(valve.get("directory"), name), Path("/dev/stdout"))

    def test_the_access_line_names_the_request_without_its_secrets(self):
        line = re.sub(
            r"%(?:\{([^}]+)\}[a-z]|([A-Za-z]))",
            lambda m: REQUEST[m[1] or m[2]],
            self.built_xml(SERVER_XML).find(".//Valve").get("pattern"),
        )
        self.assertNotIn("PLANTED", line)
        for field in ("X-Real-IP", "t", "m", "U", "s", "b"):
            with self.subTest(field=field):
                self.assertIn(REQUEST[field], line)

    def test_no_address_can_carry_the_session_id(self):
        session = self.built_xml(WEB_XML).find("session-config")
        self.assertEqual(
            [mode.text for mode in session.iter("tracking-mode")], ["COOKIE"]
        )

    def test_errors_and_sign_ins_reach_stdout_once(self):
        logback = self.built_xml(LOGBACK)
        targets = {
            item.get("name"): (
                item.get("class").rpartition(".")[2],
                item.findtext("Target"),
            )
            for item in logback.iter("appender")
        }
        self.assertEqual(
            [targets[ref.get("ref")] for ref in logback.iter("appender-ref")],
            [("ConsoleAppender", "System.out")],
        )

    def test_the_thread_name_ends_before_a_secret_or_a_line_break(self):
        pattern = self.built_xml(LOGBACK).findtext(".//pattern")
        regex, new = re.search(
            r"\[%[-.\d]*replace\(%t\)\{'(.+)', '(.*)'\}\]", pattern
        ).groups()
        for rest in (
            "?token=PLANTED",
            ";jsessionid=PLANTED",
            ";jsessionid=PLANTED?a",
            "\r\nFORGED;a\nFORGED",
            "?a\nFORGED",
        ):
            with self.subTest(rest=rest):
                self.assertEqual(
                    re.sub(regex, new, f"exec-6 - https://wiki.example/bin/view{rest}"),
                    "exec-6 - https://wiki.example/bin/view",
                )

    def test_a_line_break_in_a_sign_in_name_starts_no_new_line(self):
        pattern = self.built_xml(LOGBACK).findtext(".//pattern")
        regex, new = re.search(
            r"%[-.\d]*replace\(%m\)\{'(.+)', '(.*)'\}", pattern
        ).groups()
        self.assertEqual(
            re.sub(regex, new, "Authentication failure with login [a\r\nFORGED]"),
            "Authentication failure with login [a FORGED]",
        )

    def test_the_longest_sign_in_name_stays_one_line(self):
        pattern = self.built_xml(LOGBACK).findtext(".//pattern")
        limits = dict(re.findall(r"%(?:\.-(\d+))?replace\(%([tm])\)", pattern))
        self.assertEqual(sorted(limits.values()), ["m", "t"])
        self.assertLess(sum(map(int, limits)) * BYTES_PER_CHARACTER, DOCKER_LINE_LIMIT)

    def test_tomcat_writes_its_own_messages_to_the_console_only(self):
        handlers = dict(line.split(" = ") for line in self.built(JULI).splitlines())
        self.assertEqual(
            handlers,
            dict.fromkeys(
                ("handlers", ".handlers"), "java.util.logging.ConsoleHandler"
            ),
        )

    def test_the_build_fails_when_a_stock_file_changed_its_shape(self):
        for path, old, new in (
            (SERVER_XML, "AccessLogValve", "ExtendedAccessLogValve"),
            (WEB_XML, "session-timeout", "timeout"),
            (JULI, "AsyncFileHandler", "FileHandler"),
            (LOGBACK, "[%t]", "[%thread]"),
            (LOGBACK, "%m ", "%msg "),
            (LOGBACK, '"filelog"', '"file"'),
            (LOGBACK, "  </root>", '    <appender-ref ref="second"/>\n  </root>'),
        ):
            with self.subTest(path=path, new=new):
                stock = {**STOCK, path: STOCK[path].replace(old, new)}
                self.assertNotEqual(self.build(stock), {0})


if __name__ == "__main__":
    unittest.main()
