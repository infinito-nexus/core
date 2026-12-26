from pathlib import Path

from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        """
        Args:
            terms: ignored.
            variables: hold ``PROBE_LOOKUPS``, lookup name -> its answer.

        Returns:
            The answer for the lookup name this file is linked under.
        """
        return [variables["PROBE_LOOKUPS"][Path(__file__).stem]]
