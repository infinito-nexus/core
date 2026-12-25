import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-hugo/files/shell/design_overlay.sh"
PARTIALS = "layouts/_partials/layouts"
UPSTREAM = {
    "layouts/baseof.html": (
        "<head>\n<title>\n  {{ with .Title }}{{ . }} | {{ end }}Hugo\n</title>\n"
        '<meta charset="utf-8">\n</head>\n'
    ),
    f"{PARTIALS}/head/head.html": (
        '<link rel="icon" href="/favicon.ico">\n<link rel=mask-icon href="/mask.svg">\n'
    ),
    f"{PARTIALS}/header/header.html": '<a class="brand" href="/">HUGO</a>\n',
    f"{PARTIALS}/footer.html": '<img src="/images/hugo-logo-wide.svg" alt="Hugo">\n',
}


class TestDesignOverlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "hugo docs"
        self.design = Path(tmp.name) / "design"
        self.design.mkdir()
        shutil.copy(SCRIPT, self.design / "apply.sh")
        (self.src / "static").mkdir(parents=True)
        for name, content in UPSTREAM.items():
            self.write(self.src / name, content)

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def bring_logos(self):
        self.write(self.design / "static/images/design-logo-frame.svg", "<svg/>")

    def bring_title(self):
        self.write(self.design / "env", "export HUGO_TITLE=Corporate\n")

    def apply(self):
        return subprocess.run(
            ["sh", str(self.design / "apply.sh"), str(self.src)],
            capture_output=True,
            text=True,
            check=False,
        )

    def site(self):
        return {
            name: (self.src / name).read_text()  # nocheck: cache-read tempdir
            for name in UPSTREAM
        }

    def test_logos_without_a_title_leave_the_title_of_the_site_alone(self):
        self.bring_logos()
        done = self.apply()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.src / "static/images/design-logo-frame.svg").is_file())
        self.assertEqual(
            self.site(),
            {
                **UPSTREAM,
                f"{PARTIALS}/head/head.html": '<link rel="icon" href="/favicon.ico">\n',
                f"{PARTIALS}/footer.html": (
                    '<img src="/images/design-logo-frame.svg" alt="Hugo">\n'
                ),
            },
        )

    def test_a_title_without_logos_takes_only_the_title_block_out_of_the_page(self):
        self.bring_title()
        done = self.apply()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.site(),
            {
                **UPSTREAM,
                "layouts/baseof.html": '<head>\n<meta charset="utf-8">\n</head>\n',
                f"{PARTIALS}/header/header.html": (
                    '<a class="brand" href="/">{{ site.Title }}</a>\n'
                ),
            },
        )

    def test_a_template_upstream_changed_stops_the_build_and_is_named(self):
        self.bring_logos()
        self.bring_title()
        for name, content in {
            **dict.fromkeys(UPSTREAM, "<p>rewritten</p>\n"),
            "layouts/baseof.html": UPSTREAM["layouts/baseof.html"] * 2,
        }.items():
            with self.subTest(name=name):
                for path, upstream in UPSTREAM.items():
                    self.write(self.src / path, upstream)
                self.write(self.src / name, content)
                done = self.apply()
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(name, done.stderr)


if __name__ == "__main__":
    unittest.main()
