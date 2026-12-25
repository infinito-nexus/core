import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-drupal/files/php/administrator.php"
OWNER = {"mail": "owner@example.invalid", "name": "owner", "password": "first"}
SUCCESSOR = {"mail": "next@example.invalid", "name": "next", "password": "second"}
STAND_IN = """<?php
namespace Drupal\\user\\Entity {
    final class User
    {
        public static array $kept = [];
        public function __construct(private int $id, private array $fields) {}
        public static function load(int $id): self { return new self($id, self::$kept[$id]); }
        public function id(): int { return $this->id; }
        public function getAccountName(): string { return $this->fields['name']; }
        public function getEmail(): string { return $this->fields['mail']; }
        public function getPassword(): string { return $this->fields['password']; }
        public function isActive(): bool { return $this->fields['active']; }
        public function setUsername(string $name): self { return $this->with('name', $name); }
        public function setEmail(string $mail): self { return $this->with('mail', $mail); }
        public function setPassword(string $password): self { return $this->with('password', $password); }
        public function activate(): self { return $this->with('active', true); }
        public function save(): void { self::$kept[$this->id] = ['link' => self::$kept[$this->id]['link']] + $this->fields; }
        private function with(string $field, mixed $value): self { $this->fields[$field] = $value; return $this; }
    }
}
namespace {
    use Drupal\\user\\Entity\\User;
    final class Drupal
    {
        public static function entityTypeManager(): self { return new self(); }
        public static function service(string $id): self { return new self(); }
        public function getStorage(string $type): self { return $this; }
        public function check(string $given, string $kept): bool { return $given === $kept; }
        public function deleteAssociation(int $id): void { User::$kept[$id]['link'] = ''; }
        public function loadByProperties(array $wanted): array
        {
            $named = array_filter(User::$kept, static fn (array $kept): bool => $kept['name'] === $wanted['name']);
            return array_combine(array_keys($named), array_map(User::load(...), array_keys($named)));
        }
    }
    User::$kept = json_decode(file_get_contents('accounts.json'), true);
    register_shutdown_function(static fn () => file_put_contents('accounts.json', json_encode(User::$kept)));
    chdir(__DIR__);
}
"""


@unittest.skipUnless(shutil.which("php"), "php is required")
class TestAdministrator(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.site = Path(temporary.name)
        (self.site / "stand_in.php").write_text(STAND_IN)

    def deploy(self, wanted: dict, accounts: dict) -> tuple[int, str, dict]:
        """
        Args:
            wanted: name, mail address and password of the platform administrator.
            accounts: accounts of the site by their id.

        Returns:
            Exit status and output of the script, and the accounts after it.
        """
        kept = self.site / "accounts.json"
        kept.write_text(json.dumps(accounts))
        done = subprocess.run(
            ["php", "-d", "auto_prepend_file=stand_in.php", str(SCRIPT)],
            cwd=self.site,
            input=json.dumps(wanted),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        return done.returncode, done.stdout, json.loads(read_text(str(kept)))

    def test_the_owner_keeps_the_link_to_keycloak(self):
        account = {**OWNER, "active": True, "link": "owner"}
        for change, answer in (({}, "current\n"), ({"active": False}, "changed\n")):
            with self.subTest(answer):
                result = self.deploy(OWNER, {"1": account | change})
                self.assertEqual((0, answer, {"1": account}), result)

    def test_a_successor_takes_the_account_without_the_link_of_the_owner(self):
        code, _, accounts = self.deploy(
            SUCCESSOR, {"1": {**OWNER, "active": True, "link": "owner"}}
        )
        self.assertEqual(0, code)
        self.assertEqual({"1": {**SUCCESSOR, "active": True, "link": ""}}, accounts)

    def test_an_account_with_the_wanted_name_stops_the_deploy(self):
        accounts = {
            "1": {**OWNER, "active": True, "link": "owner"},
            "7": {**SUCCESSOR, "active": True, "link": "next"},
        }
        code, _, after = self.deploy(SUCCESSOR, accounts)
        self.assertNotEqual(0, code)
        self.assertEqual(accounts, after)


if __name__ == "__main__":
    unittest.main()
