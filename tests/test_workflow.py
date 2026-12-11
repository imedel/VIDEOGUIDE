import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from docx import Document

from videoguide.analysis import analyze, probe
from videoguide.export import export
from videoguide.project import Project, replace_interval
from videoguide.tools import Cancelled, Job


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
            options = {"word": True, "pdf": bool(shutil.which("soffice")), "images": True,
                       "times": True, "pending": False, "language": "es"}
            outputs, error = export(project, path / "Guía final", metadata, steps, options, Job())
            self.assertIsNone(error)
            document = Document(outputs[0])
            self.assertEqual(document.paragraphs[0].text, metadata["title"])
            self.assertTrue(document.inline_shapes)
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


if __name__ == "__main__":
    unittest.main()
