def ansible_bool(value):
    """
    Args:
        value: a rendered Jinja value, a bool or its string form.

    Returns:
        The value as Ansible's ``bool`` filter reads it.
    """
    return (
        value
        if isinstance(value, bool)
        else str(value).strip().lower() in ("true", "yes", "1")
    )


__all__ = ["ansible_bool"]
