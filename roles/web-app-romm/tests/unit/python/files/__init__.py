import importlib.util
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parents[6]
SCRIPTS = PROJECT_ROOT / "roles" / "web-app-romm" / "files" / "python"

__all__ = ["PROJECT_ROOT", "load_script"]


def load_script(name):
    """Return a fresh module of one of the role's scripts.

    Args:
        name: file name of the script without its suffix.
    """
    spec = importlib.util.spec_from_file_location(
        f"romm_{name}", SCRIPTS / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
