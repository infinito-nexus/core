from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from tests.utils.unprivileged import unprivileged

from ._pod_tasks import FIXTURES
from ._start import StartCase

if TYPE_CHECKING:
    from collections.abc import Sequence


class ApacheStartCase(StartCase):
    command: ClassVar[Sequence[str]] = (str(FIXTURES / "apache2-foreground"),)

    @unprivileged
    def test_the_pod_starts_apache_with_the_folders_it_writes(self) -> None:
        _, done = self.start()
        self.assertEqual("Apache serves\n", done.stdout, done.stderr)
