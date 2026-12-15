"""CLI entry point package for AI model pin updates."""

from pathlib import Path

CACHE_DIR: Path = Path.home() / ".cache" / "infinito-model-updater"

__all__ = ["CACHE_DIR"]
