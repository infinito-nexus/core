from __future__ import annotations


class BackupError(Exception):
    pass


class BusyError(BackupError):
    pass


class LateError(BackupError):
    pass


class LostError(BackupError):
    pass
