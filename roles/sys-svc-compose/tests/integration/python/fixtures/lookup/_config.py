from __future__ import annotations

from ansible.plugins.lookup import LookupBase


class LookupModule(LookupBase):
    def run(self, terms, variables, **kwargs):
        declared = {"ref_kind": variables["STUB_REF_KIND"]}
        return [declared.get(terms[1].rsplit(".", 1)[-1], "")]
