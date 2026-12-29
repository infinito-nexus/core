import importlib.util
import re
import time
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.jinja import render_strict

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-container/files/python/redact.py"
RULES_FILE = PROJECT_ROOT / "group_vars/all/22_logging.yml"

_SPEC = importlib.util.spec_from_file_location("hlth_container_redact", SCRIPT)
redact_module = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(redact_module)

PYTHON_ONLY_SYNTAX = re.compile(r"\(\?<?[=!]|\\[1-9]|\(\?P=")
CANARY = "Canary-Value-1"
DOCKER_LINE_BYTES = 16384
SECONDS_PER_LINE = 1.0
KEY_LINE = "Canary/Value/1".ljust(64, "A")


def shared_document() -> dict:
    data = load_yaml_any(str(RULES_FILE))
    return {
        "replacement": data["LOG_REDACTION_REPLACEMENT"],
        "rules": [
            {
                **rule,
                "pattern": render_strict(
                    rule["pattern"],
                    variables=data,
                    var_name=rule["name"],
                    err_prefix="LOG_REDACTION_RULES",
                ),
            }
            for rule in data["LOG_REDACTION_RULES"]
        ],
    }


class TestSharedRedactionRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.document = shared_document()
        cls.replacement, cls.rules = redact_module.load_rules(cls.document)

    def assert_hidden(self, line: str, secret: str) -> None:
        result = redact_module.redact(line, self.replacement, self.rules)
        self.assertNotIn(secret, result)
        self.assertIn(self.replacement, result)

    def test_every_rule_compiles_with_exactly_one_capture_group(self) -> None:
        self.assertEqual(len(self.rules), len(self.document["rules"]))

    def test_every_rule_stays_inside_the_re2_subset_alloy_runs(self) -> None:
        offenders = [
            rule["name"]
            for rule in self.document["rules"]
            if PYTHON_ONLY_SYNTAX.search(rule["pattern"]) or "`" in rule["pattern"]
        ]
        self.assertEqual([], offenders)

    def test_a_key_value_password_is_hidden(self) -> None:
        self.assert_hidden(
            "login failed password=Synth3tic-Canary-Pass for biber",
            "Synth3tic-Canary-Pass",
        )

    def test_a_json_secret_is_hidden(self) -> None:
        self.assert_hidden(
            '{"client_secret": "canary-client-secret-value", "user": "biber"}',
            "canary-client-secret-value",
        )

    def test_an_authorization_header_is_hidden(self) -> None:
        self.assert_hidden(
            "Authorization: Basic Y2FuYXJ5OmNhbmFyeS1wYXNz",
            "Y2FuYXJ5OmNhbmFyeS1wYXNz",
        )

    def test_a_bearer_token_is_hidden(self) -> None:
        self.assert_hidden(
            "upstream call with bearer canaryBearerToken0123456789",
            "canaryBearerToken0123456789",
        )

    def test_a_url_password_is_hidden(self) -> None:
        self.assert_hidden(
            "connecting to postgres://app:canaryDbPass42@db:5432/app",
            "canaryDbPass42",
        )

    def test_a_json_web_token_is_hidden(self) -> None:
        token = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJjYW5hcnkifQ.c2lnbmF0dXJlLWNhbmFyeQ"
        self.assert_hidden(f"session {token} accepted", token)

    def test_an_oauth_code_in_a_query_string_is_hidden(self) -> None:
        self.assert_hidden(
            '"GET /login/generic_oauth?state=abc&code=canaryAuthCode77 HTTP/1.1" 302',
            "canaryAuthCode77",
        )

    def test_an_aws_access_key_id_is_hidden(self) -> None:
        self.assert_hidden("using key AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE")

    def test_every_secret_of_a_canary_line_is_hidden(self) -> None:
        line = (
            "INFINITO-CANARY password=Canary-Pass-1 token=Canary-Token-2 "
            "Authorization: Bearer Canary-Bearer-3abcdef"
        )
        result = redact_module.redact(line, self.replacement, self.rules)
        for secret in ("Canary-Pass-1", "Canary-Token-2", "Canary-Bearer-3abcdef"):
            self.assertNotIn(secret, result)
        self.assertIn("INFINITO-CANARY", result)

    def test_a_line_without_secrets_is_left_unchanged(self) -> None:
        line = '10.0.0.1 - - "GET /index.html HTTP/1.1" 200 512 user biber logged in'
        self.assertEqual(line, redact_module.redact(line, self.replacement, self.rules))

    def test_only_the_secret_of_each_form_is_replaced(self) -> None:
        for before, secret, after in (
            ("DB_PASS=", CANARY, " for biber"),
            ("auth: { user: 'app', pass: '", CANARY, "' }"),
            ("MYSQL_PWD=", CANARY, ""),
            ("redis://:", CANARY, "@cache:6379/0"),
            ("mysql -p", CANARY, " app"),
            ("+ mysqldump -h db -uroot -p'", CANARY, "' app"),
            ("ENCRYPTION_KEY=", CANARY, ""),
            ("ACTIVE_RECORD_ENCRYPTION_PRIMARY_KEY=", CANARY, ""),
            ("SEAL_KEY_PREVIOUS=", CANARY, ""),
            ("APP_KEY=", f"base64:{CANARY}==", " for biber"),
            ("AUTH_SALT=", CANARY, ""),
            ("COOKIE_HASH=", CANARY, ""),
            ("db_key_base: ", CANARY, ""),
            ("  encrypted_settings_key_base: ", CANARY, ""),
            ("TELEGRAM_API_HASH=", CANARY, ""),
            ("BASIC_AUTH_B64=", CANARY, " for biber"),
            ("SESSION_ID=", CANARY, ""),
            ("+ curl -u admin:", CANARY, " https://localhost:9200"),
            ("+ curl --user=admin:", CANARY, " https://localhost:9200"),
            ("+ curl -u 'admin:", CANARY, "' https://localhost:9200"),
            ('["curl","-u","admin:', CANARY, '","https://localhost:9200"]'),
            ("requirepass ", CANARY, ""),
            ("Unseal Key 1: ", CANARY, ""),
            ("tokenValue=", CANARY, ""),
            ("CREATE USER 'app'@'%' IDENTIFIED BY '", CANARY, "';"),
            ("IDENTIFIED WITH caching_sha2_password BY '", f"a {CANARY}", "';"),
            ('CREATE USER app IDENTIFIED BY "', f"it's a {CANARY}", '";'),
            ("ALTER USER app WITH PASSWORD '", CANARY, "'"),
            ("ALTER USER app WITH ENCRYPTED PASSWORD '", CANARY, "'"),
            ('ALTER ROLE "app" WITH LOGIN PASSWORD \'', f'a "b" {CANARY}', "'"),
            ("LDAP_ROOT_PW=", CANARY, ""),
            ("app --dbpass=", CANARY, " --host db"),
            ("$CFG->dbpass = '", CANARY, "';"),
            ('"bindCredential": ', f'[ "first", "{CANARY}"]', ', "user": "biber"'),
            ('{"passwords":', f'["a]b","{CANARY}"]', ',"user":"biber"}'),
            ("password='", f'say "no" {CANARY}', "' for biber"),
            ('password="', f"a'!{CANARY}", '" for biber'),
            ("app --password '", f'say "no" {CANARY}', "' --host db"),
            ("GET /wp-login.php?action=rp&key=", CANARY, "&login=admin"),
            ("GET /?session=", CANARY, " HTTP/1.1"),
            ("GET /?jwt=", CANARY, " HTTP/1.1"),
            ("Cookie: ", f"session={CANARY}", ""),
            ("Cookie: ", f"lang=en; session={CANARY}; theme=dark", ""),
            ("Cookie: ", f'lang=en; session="{CANARY}"', ""),
            ('{"cookie": "', f"a=b; session={CANARY}", '", "user": "biber"}'),
            ('password="', f"correct horse {CANARY}", '" for biber'),
            ("password='", f"correct horse {CANARY}", "' for biber"),
            ('{"password": "', f'it\'s \\"a\\" {CANARY}', '", "user": "biber"}'),
            ('{"m":"{\\"password\\":\\"', CANARY, '\\",\\"error\\":\\"refused\\"}"}'),
            ('{"m":"{\\"password\\":\\"', f'a\\\\\\"b {CANARY}', '\\"}"}'),
            ("'password' => '", CANARY, "', 'host' => 'db'"),
            ("[password] => ", CANARY, ""),
            ("DB_PASSWORD=", f"correct,{CANARY}", " for biber"),
            ("password=", CANARY, ",user=biber"),
            ('{"m":"[\\"--requirepass\\",\\"', CANARY, '\\"]"}'),
            ("app --db-password ", CANARY, " --host db"),
            ("redis-server --requirepass ", CANARY, ""),
            ("app --password '", f"correct horse {CANARY}", "' --host db"),
            ('["redis-server","--requirepass","', CANARY, '","--port","6379"]'),
            ("['app', '--password', '", f"a {CANARY}", "', '--host', 'db']"),
            ("<password>", CANARY, "</password><user>biber</user>"),
            ('<password type="plain">', CANARY, "</password>"),
            ("<password>", CANARY, "<\\/password>"),
            ("<password><![CDATA[", f"{CANARY}]]>", "</password>"),
            (
                "-----BEGIN PRIVATE KEY-----",
                f"\\n{KEY_LINE}\\n",
                "-----END PRIVATE KEY-----",
            ),
            ("2026-12-25T10:00:00+0000 node app[12]: ", KEY_LINE, ""),
            ("", KEY_LINE, ""),
            (
                "-----BEGIN RSA PRIVATE KEY-----",
                f"\\nProc-Type: 4,ENCRYPTED\\n{KEY_LINE}\\n",
                "-----END RSA PRIVATE KEY-----",
            ),
        ):
            line = f"{before}{secret}{after}"
            with self.subTest(line=line):
                self.assertEqual(
                    f"{before}{self.replacement}{after}",
                    redact_module.redact(line, self.replacement, self.rules),
                )

    def test_a_secret_next_to_another_one_is_hidden(self) -> None:
        for line in (
            f"sh -c DB_PASSWORD=first;mysql -uroot -p{CANARY} app",
            f"password=first,token = {CANARY}",
            f"token=first,Bearer {CANARY}",
            f"token=first&&password={CANARY}",
            f"token: Bearer {CANARY}",
            f"app --token Bearer {CANARY}",
            f"app --api-key-header Authorization: Basic {CANARY}",
            f"app --password first --token {CANARY}",
            f"<token>first</token><password>{CANARY}</password>",
            f'{{"m":"host=db password=\\"{CANARY}\\" refused"}}',
        ):
            with self.subTest(line=line):
                self.assert_hidden(line, CANARY)

    def test_a_harmless_line_is_left_unchanged(self) -> None:
        for line in (
            "compass=north",
            "bypass: true",
            "passed=12 passes=3",
            "ssh -p 22 host",
            "ssh -p22 host",
            "mysql -p app",
            "mysql -P3306 -h db",
            "docker run -p8080:80 nginx",
            "tokenizer=bert",
            "tokenized: 12 lines",
            "KEY=value",
            "PRIMARY_KEY=id",
            "SORT_KEY=name",
            "CACHE_KEY=user:1",
            "SERVER_KEYCLOAK_URL=https://auth.example.org",
            "design_key=blue",
            "basalt=1",
            "PWD=/srv/app",
            "ports: [ 80, 443 ]",
            "Cookies: enabled",
            "http://app.example.org:8080/x",
            'password authentication failed for user "app"',
            "a container identified by its name",
            "app - password authentication failed",
            "app --tokenizer bert",
            "app --password --host db",
            "docker run -u 1000:1000 nginx",
            "app -u https://app.example.org/x",
            "redis-server --requirepass --port 6379",
            "session_idle_timeout=30",
            "-----BEGIN CERTIFICATE-----",
            f"pulled image sha256:{'0a' * 32}",
            f"No such container: {'0a' * 32}",
            "NoClassDefFoundError: org/example/models/sessions/infinispan/UserSessionProviderFactory",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    line, redact_module.redact(line, self.replacement, self.rules)
                )

    def test_a_hostile_line_of_full_length_is_redacted_in_time(self) -> None:
        for start, unit in (
            ("authorization:", " "),
            ("", "authorization:"),
            ("", "token"),
            ("", "password"),
            ("", "app_key_"),
            ("password='", "a'"),
            ("password: [ '", "a]"),
            ("identified by '", "\\"),
            ("", "mysql "),
            ("", "cookie:"),
            ("cookie: ", "a=b;"),
            ("", "a."),
            ("", "a://"),
            ("", "-eyJabcdefgh"),
            ("", "password>"),
            ("", "password "),
            ("password=", "a,"),
            ("-----BEGIN PRIVATE KEY-----", "-"),
            ("", " --password "),
            (" --", "password-"),
            ("password=", "a,b="),
            ('password\\":\\"', "a\\\\"),
            ("", "-----BEGIN "),
            (": ", "A"),
            ("", " -u a"),
            (" -u ", "a"),
            ("", "requirepass "),
            ("", "unseal key "),
        ):
            line = (start + unit * DOCKER_LINE_BYTES)[:DOCKER_LINE_BYTES]
            with self.subTest(start=start, unit=unit):
                began = time.process_time()
                redact_module.redact(line, self.replacement, self.rules)
                self.assertLess(time.process_time() - began, SECONDS_PER_LINE)

    def test_the_text_around_a_secret_survives(self) -> None:
        result = redact_module.redact(
            "password=Canary-Pass-1 for biber", self.replacement, self.rules
        )
        self.assertEqual(f"password={self.replacement} for biber", result)


class TestRuleLoading(unittest.TestCase):
    def test_a_pattern_without_a_capture_group_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            redact_module.load_rules(
                {"replacement": "x", "rules": [{"name": "bad", "pattern": "secret"}]}
            )

    def test_a_pattern_with_two_capture_groups_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            redact_module.load_rules(
                {
                    "replacement": "x",
                    "rules": [{"name": "bad", "pattern": "(a)=(b)"}],
                }
            )

    def test_a_document_without_replacement_fails_loudly(self) -> None:
        with self.assertRaises(KeyError):
            redact_module.load_rules({"rules": []})


if __name__ == "__main__":
    unittest.main()
