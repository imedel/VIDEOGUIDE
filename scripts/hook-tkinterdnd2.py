import platform
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

datas = collect_data_files("tkinterdnd2")
system = {"win32": "win", "darwin": "osx"}.get(sys.platform, "linux")
arch = {"amd64": "x64", "x86_64": "x64", "i386": "x86",
        "i686": "x86", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
binaries = [entry for entry in collect_dynamic_libs("tkinterdnd2")
            if Path(entry[1]).name == f"{system}-{arch}"]
