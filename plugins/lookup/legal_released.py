from __future__ import annotations

from pathlib import Path
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.legal.pages.register import released
from utils.legal.pages.sources import register, texts


class LookupModule(LookupBase):
    def run(self, terms, variables: dict[str, Any] | None = None, **kwargs):
        """
        Args:
            terms: none.
            variables: the play variables; ``playbook_dir`` is the repository root.

        Returns:
            Whether a lawyer checked every text block of web-svc-legal in its
            current wording in every language.
        """
        if terms:
            raise AnsibleError("lookup('legal_released') takes no terms")
        root = Path(str((variables or {})["playbook_dir"]))
        return [released(texts(root), register(root))]
