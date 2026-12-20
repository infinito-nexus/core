from __future__ import annotations


def incus_snapshot_grants(
    names: list,
    certificates: list,
    project_prefix: str,
    certificate_prefix: str,
    marker: str,
) -> list[dict[str, str]]:
    """Args:
        names: the instances with ``snapshot_certificate`` on.
        certificates: ``incus query /1.0/certificates?recursion=1``.
        project_prefix: the prefix of an instance's project, ``home-``.
        certificate_prefix: the prefix of a snapshot certificate's name, ``snap-``.
        marker: the description the role writes on each trust entry it creates.

    Returns:
        ``{"fingerprint", "project", "instance"}`` per trusted snapshot
        certificate the role created that is restricted to exactly its
        instance's project.
    """
    return [
        {
            "fingerprint": certificate["fingerprint"],
            "project": f"{project_prefix}{name}",
            "instance": name,
        }
        for name in names
        for certificate in certificates
        if certificate["name"] == f"{certificate_prefix}{name}"
        and certificate["description"] == marker
        and certificate["restricted"] is True
        and certificate["projects"] == [f"{project_prefix}{name}"]
    ]


class FilterModule:
    def filters(self):
        return {"incus_snapshot_grants": incus_snapshot_grants}
