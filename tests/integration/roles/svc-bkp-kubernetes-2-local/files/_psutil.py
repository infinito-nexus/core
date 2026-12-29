from types import SimpleNamespace


def disk_usage(_path):
    return SimpleNamespace(percent=100, used=2**40, free=0)
