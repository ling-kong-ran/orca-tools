"""Only ship the reviewed Toolkit sources. Never include runtime settings or dependencies."""
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]


def package(path):
    source = ROOT/'plugins/toolkit'
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as archive:
        for name in (ROOT/'desktop/toolkit-files.txt').read_text(encoding='ascii').splitlines():
            file = source/name
            if not file.is_file() or file.resolve() != file or not file.is_relative_to(source) or '..' in file.parts:
                raise ValueError(name)
            archive.write(file, name)


def extract(directory):
    if getattr(sys, 'frozen', False):
        path = Path(sys._MEIPASS)/'toolkit.zip'
    else:
        path = Path(directory)/'toolkit.zip'
        package(path)
    target = Path(directory)/'toolkit'
    with ZipFile(path) as archive:
        archive.extractall(target)
    return target
