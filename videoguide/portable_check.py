"""Exercise the bundled executables and models with a short clip on the build runner."""

import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from .analysis import analyze, probe
from .export import export
from .project import Project
from .tools import Job, ffmpeg, ffplay


def run_check(sample, report):
    try:
        with TemporaryDirectory(prefix="Vídeo a Guía ") as temporary:
            folder = Path(temporary)
            image = folder / "Pantalla.jpg"
            picture = Image.new("RGB", (640, 360), "white")
            font_path = Path("C:/Windows/Fonts/arial.ttf")
            font = ImageFont.truetype(str(font_path), 38) if font_path.is_file() else ImageFont.load_default(size=38)
            ImageDraw.Draw(picture).text((40, 100), "Cell Size: 20", font=font, fill="black")
            picture.save(image)
            video = folder / "Demostración.mp4"
            job = Job()
            job.run([ffmpeg(), "-v", "error", "-loop", "1", "-i", image, "-i", sample,
                     "-shortest", "-t", "4", "-vf", "format=yuv420p", "-c:v", "mpeg4",
                     "-c:a", "aac", "-threads", "1", video])
            job.run([ffplay(), "-version"])
            info = probe(video, job)
            project = Project.create(folder / "Mi guía.vgproj", video)
            config = {"start": 0, "end": info["duration"], "kind": "screen", "language": "es",
                      "detail": "low", "crop": None, "ocr": "spa+eng",
                      "voice": "large-v3-turbo", "vision": "4b", "gpu": False}
            messages = []
            steps = analyze(project, config, job, messages.append)
            records = [item for step in steps for item in step["evidence"]]
            if not any("Cell Size" in item["text"] for item in records if item.get("image")):
                raise RuntimeError("El OCR no leyó la etiqueta de prueba.")
            if not any(item["kind"] == "Voz (automática)" and item["text"] for item in records):
                raise RuntimeError("Whisper no transcribió el audio de prueba.")
            paths, error = export(project, folder / "Guía final", project.get("document"), steps,
                                  {"word": True, "pdf": True, "images": True, "times": True,
                                   "pending": True, "language": "es"}, job)
            if error or len(paths) != 2 or paths[1].read_bytes()[:5] != b"%PDF-":
                raise RuntimeError(error or "No se produjeron Word y PDF.")
            report.write_text("\n".join([*messages, "Verificación portátil completa.\n"]), encoding="utf-8")
    except Exception:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        sys.exit(1)
