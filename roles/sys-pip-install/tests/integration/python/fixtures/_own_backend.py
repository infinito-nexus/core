import zipfile
from pathlib import Path


def build_wheel(directory, *_further):
    name = "demo_source-1.0-py3-none-any.whl"
    wheel = Path(directory) / name
    with zipfile.ZipFile(wheel, "w", strict_timestamps=False) as archive:
        archive.writestr("demo_source.py", "")
        archive.write("PKG-INFO", "demo_source-1.0.dist-info/METADATA")
        archive.write("WHEEL", "demo_source-1.0.dist-info/WHEEL")
        archive.writestr("demo_source-1.0.dist-info/RECORD", "")
    return name
