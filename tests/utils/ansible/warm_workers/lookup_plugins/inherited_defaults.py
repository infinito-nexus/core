from __future__ import annotations

from pathlib import Path

from ansible.plugins.lookup import LookupBase

from utils.cache import applications


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        """
        Args:
            terms: one roles directory.

        Returns:
            Whether this worker found its application defaults already built.
        """
        key = str(Path(terms[0]).resolve())
        inherited = key in applications._APPLICATIONS_DEFAULTS_CACHE
        applications.get_application_defaults(roles_dir=key)
        return [inherited]
