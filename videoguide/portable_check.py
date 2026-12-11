"""Exercise the bundled executables and models with a short clip on the build runner."""

import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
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
                      "voice": "large-v3-turbo", "vision": "off", "gpu": False,
                      "audio_mode": "speech"}
            messages = []
            steps = analyze(project, config, job, messages.append)
            records = [item for step in steps for item in step["evidence"]]
            if not any("Cell Size" in item["text"] for item in records if item.get("image")):
                raise RuntimeError("El OCR no leyó la etiqueta de prueba.")
            if not any(item["kind"] == "Voz (automática)" and item["text"] for item in records):
                raise RuntimeError("Whisper no transcribió el audio de prueba.")
            silent = folder / "Vídeo mudo.mp4"
            job.run([ffmpeg(), "-v", "error", "-loop", "1", "-i", image, "-an", "-t", "30",
                     "-vf", "scale=1920:1080,format=yuv420p", "-c:v", "mpeg4", "-threads", "1", silent])
            project = Project.create(folder / "Guía de vídeo mudo.vgproj", silent)
            events = []
            steps = analyze(project, {**config, "end": 30, "audio_mode": "silent",
                                      "vision": "4b", "detail": "normal"}, job,
                            progress=lambda percent, stage: events.append((percent, stage)))
            if (events[0][0] != 0 or events[-1][0] != 100
                    or sum(stage.startswith("Visión 4B") for _, stage in events) != 2
                    or not any(step.get("vision_state") == "draft" for step in steps)
                    or any(step.get("vision_state") == "fallback" for step in steps)):
                details = [file.read_text(encoding="utf-8") for file in
                           project.path.glob("evidencia/*/*/*vision.txt")]
                states = [step.get("vision_state") for step in steps]
                raise RuntimeError(f"Análisis visual de 30 s: estados {states}, progreso {events}. "
                                   f"Diagnóstico: {details}")
            messages.append("Vídeo mudo, 30 s con detalle normal: 4B y progreso de 0 a 100 % verificados.")
            broken_step = next(step for step in steps if step["action"] and step["images"])
            broken = project.path / broken_step["images"][0]
            broken.write_bytes(b"damaged image")
            paths, error = export(project, folder / "Guía final", project.get("document"), steps,
                                  {"word": True, "pdf": True, "images": True, "times": True,
                                   "pending": False, "language": "es"}, job)
            if error or len(paths) != 2 or paths[1].read_bytes()[:5] != b"%PDF-":
                raise RuntimeError(error or "No se produjeron Word y PDF.")
            doc = Document(paths[0])
            if not doc.inline_shapes or any("Por verificar" in item.text for item in doc.paragraphs):
                raise RuntimeError("Falló la recuperación de capturas o se exportaron notas internas.")
            messages.append("Se recuperó la captura dañada y se exportaron imágenes en Word y PDF.")
            report.write_text("\n".join([*messages, "Verificación portátil completa.\n"]), encoding="utf-8")
    except Exception:
        report.write_text(traceback.format_exc(), encoding="utf-8")
        sys.exit(1)
