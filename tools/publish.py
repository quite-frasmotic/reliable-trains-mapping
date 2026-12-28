"""Puts the maps and sights in a folder to be published, with an index of their versions, so that
apps only download what has changed.

Usage: publish.py MAPS_FOLDER SIGHTS.json OUTPUT_FOLDER
"""

import hashlib
import json
import pathlib
import shutil
import sys

VERSION_LENGTH = 16


def version(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:VERSION_LENGTH]


def main(maps, sights, output):
    output = pathlib.Path(output)
    files = [*sorted(pathlib.Path(maps).glob("*.json")), pathlib.Path(sights)]
    output.mkdir(parents=True)
    for path in files:
        shutil.copy(path, output)
    index = json.dumps({path.name: version(path) for path in files}, separators=(",", ":"))
    (output / "index.json").write_text(index, encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
