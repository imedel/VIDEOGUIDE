import hashlib
import json
import sys
import zipfile
from pathlib import Path


def main():
    directory = Path(sys.argv[1])
    inventory = directory / "SHA256.json"
    hashes = {}
    for file in sorted(directory.rglob("*")):
        if file.is_file() and file != inventory:
            with file.open("rb") as stream:
                hashes[file.relative_to(directory).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    inventory.write_text(json.dumps(hashes, indent=2) + "\n", encoding="utf-8")
    if len(sys.argv) == 2:
        return
    destination = Path(sys.argv[2])
    with zipfile.ZipFile(destination, "w", allowZip64=True) as archive:
        for relative in (*hashes, inventory.name):
            archive.write(directory / relative, f"{directory.name}/{relative}")


if __name__ == "__main__":
    main()
