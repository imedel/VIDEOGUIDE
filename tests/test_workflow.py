import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from docx import Document

from videoguide.analysis import analyze, probe
from videoguide.export import export
from videoguide.project import Project, replace_interval
from videoguide.tools import Cancelled, Job, ToolError


class Workflow(unittest.TestCase):
    @unittest.skipUnless(all(shutil.which(x) for x in ("ffmpeg", "ffprobe")), "FFmpeg missing")
    def test_analysis_resume_reanalysis_and_exports(self):
        with tempfile.TemporaryDirectory(prefix="Vídeo con tildes ") as temp:
            path = Path(temp)
            video = path / "Demostración.mp4"
            # Variable frame timing across two analysis checkpoints.
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc2=size=176x100:rate=12:duration=21.5",
                 "-vf", "select=not(mod(n\\,3))+eq(mod(n\\,11)\\,0)", "-fps_mode", "vfr",
                 "-c:v", "mpeg4", "-threads", "1", video],
                check=True,
            )
            project = Project.create(path / "Mi guía.vgproj", video)
            duration = probe(video, Job())["duration"]
            settings = {"start": 0.18, "end": duration, "language": "es", "detail": "low",
                        "kind": "screen", "voice": "off", "vision": "off", "ocr": "off",
                        "crop": None}
            paused = Job()

            def interrupted(message):
                if "00:00:20.180" in message:
                    paused.cancel.set()

            with self.assertRaises(Cancelled):
                analyze(project, settings, paused, interrupted)
            messages = []
            steps = analyze(project, settings, Job(), messages.append)
            self.assertTrue(any("recuperada" in message for message in messages))
            self.assertEqual(steps, analyze(project, settings, Job()))
            self.assertTrue(steps[0]["images"])
            self.assertTrue(all(step["start"] <= item["start"] < step["end"]
                                for step in steps for item in step["evidence"]))
            project.save_guide(steps)
            self.assertEqual(Project(project.path).guide(), steps)
            revised = replace_interval(steps, 0.5, 1, [])
            self.assertEqual(revised[0]["end"], 0.5)
            self.assertEqual(revised[1]["start"], 1)
            metadata = project.get("document")
            metadata["title"] = "Prueba de exportación"
            first = project.path / steps[0]["images"][0]
            first.write_bytes(b"corrupt image")
            options = {"word": True, "pdf": bool(shutil.which("soffice")), "images": True,
                       "times": True, "pending": False, "language": "es"}
            outputs, error = export(project, path / "Guía final", metadata, steps, options, Job())
            self.assertIsNone(error)
            document = Document(outputs[0])
            self.assertEqual(document.paragraphs[0].text, metadata["title"])
            self.assertEqual(len(document.inline_shapes), sum(len(step["images"]) for step in steps))
            self.assertFalse(any("Por verificar" in item.text for item in document.paragraphs))
            if options["pdf"]:
                pdf = outputs[1]
                self.assertEqual(pdf.read_bytes()[:5], b"%PDF-")
                if shutil.which("pdftotext"):
                    extracted = subprocess.check_output(["pdftotext", pdf, "-"], text=True)
                    self.assertIn(metadata["title"], extracted)
                paths, error = export(project, path / "Solo PDF", metadata, steps,
                                      {**options, "word": False}, Job())
                self.assertIsNone(error)
                self.assertEqual([item.suffix for item in paths], [".pdf"])
                self.assertFalse((path / "Solo PDF.docx").exists())


    @unittest.skipUnless(all(shutil.which(x) for x in ("ffmpeg", "ffprobe")), "FFmpeg missing")
    def test_silent_preset_and_visual_crash_keep_a_complete_guide(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            video = path / "screen.mp4"
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=176x100:rate=8",
                 "-f", "lavfi", "-i", "sine=frequency=600", "-t", "30", "-c:v", "mpeg4",
                 "-threads", "1", "-c:a", "aac", video],
                check=True,
            )
            project = Project.create(path / "guide.vgproj", video)
            config = {"start": 0, "end": 30, "kind": "screen", "language": "es", "detail": "normal",
                      "crop": None, "ocr": "off", "voice": "large-v3-turbo", "vision": "4b",
                      "audio_mode": "silent"}
            events = []

            with (patch("videoguide.analysis.vision_resources"),
                  patch("videoguide.analysis.voice_resources") as whisper,
                  patch("videoguide.analysis.vision_draft") as vision):
                vision.side_effect = ToolError("llama-mtmd-cli.exe", 3221226356, b"", b"heap corruption")
                steps = analyze(project, config, Job(),
                                progress=lambda percent, stage: events.append((percent, stage)))
                whisper.assert_not_called()
                vision.assert_called_once()

            self.assertEqual((steps[0]["start"], steps[-1]["end"]), (0, 30))
            self.assertTrue(any(step.get("vision_state") == "fallback" for step in steps))
            self.assertTrue(all(step["audio"] == "Audio desactivado" for step in steps))
            self.assertTrue(any(step["images"] for step in steps))
            percentages = [percent for percent, _ in events]
            self.assertEqual(percentages, sorted(percentages))
            self.assertEqual((percentages[0], percentages[-1]), (0, 100))


if __name__ == "__main__":
    unittest.main()
