"""Measure one analysis run. Install psutil separately on the benchmark machine."""
import argparse
import json
import tempfile
import threading
import time
from pathlib import Path

import psutil

from videoguide.analysis import analyze, probe
from videoguide.project import Project
from videoguide.tools import Job


def measure(video, voice, vision, ocr, kind, minutes):
    process = psutil.Process()
    done = threading.Event()
    usage = {"peak_tree_rss_bytes": 0, "peak_project_bytes": 0}
    with tempfile.TemporaryDirectory(prefix="videoguide-bench-") as directory:
        root = Path(directory)
        project = Project.create(root / "bench.vgproj", video)
        duration = min(probe(project.video, Job())["duration"], minutes * 60)

        def sample():
            while not done.is_set():
                rss = 0
                for item in [process, *process.children(recursive=True)]:
                    try:
                        rss += item.memory_info().rss
                    except psutil.Error:
                        continue
                total = 0
                for file in root.rglob("*"):
                    try:
                        if file.is_file():
                            total += file.stat().st_size
                    except FileNotFoundError:
                        continue
                usage["peak_tree_rss_bytes"] = max(usage["peak_tree_rss_bytes"], rss)
                usage["peak_project_bytes"] = max(usage["peak_project_bytes"], total)
                done.wait(0.25)

        monitor = threading.Thread(target=sample)
        start = time.monotonic()
        monitor.start()
        try:
            steps = analyze(project, {"start": 0, "end": duration, "language": "es", "detail": "normal",
                                      "kind": kind, "voice": voice, "vision": vision, "ocr": ocr}, Job())
        finally:
            done.set()
            monitor.join()
        seconds = time.monotonic() - start
        return {**usage, "video_seconds": duration, "elapsed_seconds": seconds,
                "elapsed_seconds_per_10min": seconds * 600 / duration, "draft_steps": len(steps),
                "voice": voice, "vision": vision, "ocr": ocr, "kind": kind}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--voice", choices=("off", "large-v3-turbo", "large-v3"), default="off")
    parser.add_argument("--vision", choices=("off", "4b", "8b"), default="off")
    parser.add_argument("--ocr", default="spa+eng")
    parser.add_argument("--kind", choices=("screen", "camera"), default="screen")
    parser.add_argument("--minutes", type=float, default=10)
    args = parser.parse_args()
    print(json.dumps(measure(**vars(args)), indent=2))
