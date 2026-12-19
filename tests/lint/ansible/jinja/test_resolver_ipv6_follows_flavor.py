from __future__ import annotations

import re
import unittest

from utils.cache.files import iter_project_files_with_content

from . import PROJECT_ROOT

LITERAL_FLAG = re.compile(r"\bipv6=(?:on|off)\b")


class TestResolverIpv6FollowsFlavor(unittest.TestCase):
    def test_no_template_hardcodes_the_resolver_family(self) -> None:
        root = f"{PROJECT_ROOT}/"
        offenders = [
            f"{path.removeprefix(root)}:{number}: {line.strip()}"
            for path, content in iter_project_files_with_content(
                extensions=(".j2", ".jinja", ".yml", ".yaml"), exclude_tests=True
            )
            for number, line in enumerate(content.splitlines(), start=1)
            if LITERAL_FLAG.search(line)
        ]
        self.assertEqual(
            offenders,
            [],
            "an nginx resolver renders ipv6={{ NETWORK_RESOLVER_IPV6 }}, so it "
            "asks for AAAA records exactly when NETWORK_IP_FAMILIES holds ipv6:\n"
            + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
