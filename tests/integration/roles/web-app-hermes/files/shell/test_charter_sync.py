import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

HOOK = PROJECT_ROOT / "roles/web-app-hermes/files/shell/charter-sync.sh"
BRANCH = "main"
CHARTER_PATH = "inner"
CHARTER = {
    "SOUL.md": "persona v1\n",
    "AGENTS.md": "read ETHIC.md\n",
    "ETHIC.md": "ethic\n",
}
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "charter",
    "GIT_AUTHOR_EMAIL": "charter@example.invalid",
    "GIT_COMMITTER_NAME": "charter",
    "GIT_COMMITTER_EMAIL": "charter@example.invalid",
}


class TestCharterSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.upstream = root / "upstream"
        self.home = root / "home"
        self.home.mkdir()
        self.clone = self.home / "charter"
        self.env = {**os.environ, **GIT_ENV}
        self._git("init", "--quiet", "--initial-branch", BRANCH, str(self.upstream))
        self.publish(CHARTER)

    def _git(self, *args: str, cwd: Path | None = None) -> None:
        subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True
        )

    def publish(self, files: dict) -> None:
        charter = self.upstream / CHARTER_PATH
        charter.mkdir(exist_ok=True)
        for name, text in files.items():
            (charter / name).write_text(text, encoding="utf-8")
        self._git("add", "--all", cwd=self.upstream)
        self._git("commit", "--quiet", "--message", "charter", cwd=self.upstream)

    def start(
        self, repository: str | None = None, skills: str = ""
    ) -> subprocess.CompletedProcess:
        env = {
            **self.env,
            "HERMES_CHARTER_REPOSITORY": (
                self.upstream.as_uri() if repository is None else repository
            ),
            "HERMES_CHARTER_BRANCH": BRANCH,
            "HERMES_CHARTER_CLONE": str(self.clone),
            "HERMES_CHARTER_SOURCE": str(self.clone / CHARTER_PATH),
            "HERMES_CHARTER_TARGET": str(self.home),
            "HERMES_CHARTER_SKILLS_SOURCE": str(self.clone / skills) if skills else "",
            "HERMES_CHARTER_SKILLS_TARGET": str(self.home / "skills" / "charter"),
        }
        return subprocess.run(
            ["sh", str(HOOK)], env=env, capture_output=True, text=True, check=False
        )

    def placed(self, name: str) -> str:
        path = self.home / name
        return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_without_a_repository_the_hook_leaves_hermes_home_alone(self):
        result = self.start(repository="")
        self.assertEqual(0, result.returncode)
        self.assertEqual([], sorted(path.name for path in self.home.iterdir()))

    def test_the_first_start_places_the_persona_and_its_context_in_hermes_home(self):
        result = self.start()
        self.assertEqual(0, result.returncode, result.stderr)
        for name, text in CHARTER.items():
            with self.subTest(name=name):
                self.assertEqual(text, self.placed(name))

    def test_a_later_start_follows_the_branch_and_drops_local_edits(self):
        self.start()
        mirrored = self.clone / CHARTER_PATH / "SOUL.md"
        mirrored.write_text("tampered\n", encoding="utf-8")
        self.publish({"SOUL.md": "persona v2\n", "CONSENT.md": "consent\n"})
        result = self.start()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("persona v2\n", self.placed("SOUL.md"))
        self.assertEqual("consent\n", self.placed("CONSENT.md"))

    def test_an_unreachable_repository_keeps_the_last_good_charter_loudly(self):
        self.start()
        result = self.start(repository=(self.home / "gone").as_uri())
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("CHARTER", result.stderr)
        self.assertEqual(CHARTER["SOUL.md"], self.placed("SOUL.md"))

    def test_no_charter_at_all_refuses_the_start_loudly(self):
        result = self.start(repository=(self.home / "gone").as_uri())
        self.assertNotEqual(0, result.returncode)
        self.assertIn("CHARTER", result.stderr)
        self.assertFalse((self.home / "SOUL.md").exists())

    def test_charter_skills_follow_the_branch_and_drop_removed_ones(self):
        skill = self.upstream / "skills" / "guest-consent"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("consent steps\n", encoding="utf-8")
        self._git("add", "--all", cwd=self.upstream)
        self._git("commit", "--quiet", "--message", "skill", cwd=self.upstream)
        result = self.start(skills="skills")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(
            "consent steps\n",
            self.placed("skills/charter/guest-consent/SKILL.md"),
        )
        self._git("rm", "--quiet", "-r", "skills", cwd=self.upstream)
        (self.upstream / "skills" / "deploy-pause").mkdir(parents=True)
        (self.upstream / "skills" / "deploy-pause" / "SKILL.md").write_text(
            "pause steps\n", encoding="utf-8"
        )
        self._git("add", "--all", cwd=self.upstream)
        self._git("commit", "--quiet", "--message", "swap", cwd=self.upstream)
        result = self.start(skills="skills")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.home / "skills" / "charter" / "guest-consent").exists())
        self.assertEqual(
            "pause steps\n", self.placed("skills/charter/deploy-pause/SKILL.md")
        )

    def test_a_charter_without_a_persona_refuses_the_start(self):
        (self.upstream / CHARTER_PATH / "SOUL.md").unlink()
        self._git("commit", "--quiet", "--all", "--message", "drop", cwd=self.upstream)
        result = self.start()
        self.assertNotEqual(0, result.returncode)
        self.assertFalse((self.home / "SOUL.md").exists())


if __name__ == "__main__":
    unittest.main()
