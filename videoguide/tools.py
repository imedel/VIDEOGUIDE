import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path


ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
ENGINE_ROOT = ROOT / "engines" if getattr(sys, "frozen", False) else ROOT.parent / "engines"


class Cancelled(Exception):
    pass


class ToolError(RuntimeError):
    def __init__(self, tool, returncode, output, error):
        detail = error.decode("utf-8", "replace").strip()
        super().__init__(f"{tool} (código {returncode}): {detail[-1400:]}")
        self.stdout = output


class Job:
    def __init__(self):
        self.cancel = threading.Event()
        self.paused = threading.Event()

    def checkpoint(self):
        while self.paused.is_set():
            if self.cancel.wait(0.15):
                raise Cancelled()
        if self.cancel.is_set():
            raise Cancelled()

    def run(self, args, *, env=None, timeout=None):
        if self.cancel.is_set():
            raise Cancelled()
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        with subprocess.Popen([str(arg) for arg in args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=env, creationflags=flags) as process:
            started = time.monotonic()
            while True:
                try:
                    out, err = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    if self.cancel.is_set() or (timeout and time.monotonic() - started > timeout):
                        process.kill()
                        process.communicate()
                        if self.cancel.is_set():
                            raise Cancelled()
                        raise RuntimeError(f"{Path(args[0]).name} agotó el tiempo de espera.")
            if process.returncode:
                raise ToolError(Path(args[0]).name, process.returncode, out, err)
        return out, err.decode("utf-8", "replace")


def executable(name, *relative_paths, required=True):
    suffix = ".exe" if os.name == "nt" else ""
    for path in relative_paths:
        local = ENGINE_ROOT / path
        if local.is_file():
            return str(local)
    if not getattr(sys, "frozen", False):
        found = shutil.which(name + suffix)
        if found:
            return found
    if required:
        raise RuntimeError(f"No se encontró {name}. Consulta README.md para preparar los motores.")
    return None


def ffmpeg():
    return executable("ffmpeg", "ffmpeg/ffmpeg.exe", "ffmpeg/ffmpeg")


def ffprobe():
    return executable("ffprobe", "ffmpeg/ffprobe.exe", "ffmpeg/ffprobe")


def ffplay():
    return executable("ffplay", "ffmpeg/ffplay.exe", "ffmpeg/ffplay", required=False)
