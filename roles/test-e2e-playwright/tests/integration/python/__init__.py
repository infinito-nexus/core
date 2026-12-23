from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parents[5]
ROLE: Path = PROJECT_ROOT / "roles" / "test-e2e-playwright"

__all__ = ["PROJECT_ROOT", "ROLE"]
