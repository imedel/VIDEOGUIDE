import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.shared import Inches, Pt
from PIL import Image

from .project import timestamp
from .tools import executable


LABELS = {
    "es": ("Objetivo", "Vídeo de origen", "Requisitos previos", "Procedimiento",
           "Ubicación", "Parámetros", "Resultado", "Por verificar", "Comprobación final"),
    "en": ("Objective", "Source video", "Prerequisites", "Procedure",
           "Location", "Parameters", "Result", "To verify", "Final checks"),
}


def clean(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(value)).strip()


def build_docx(project, metadata, steps, path, options):
    label = LABELS[options["language"]]
    doc = Document()
    doc.core_properties.title = clean(metadata["title"])
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(clean(metadata["title"]), 0)
    if metadata["objective"].strip():
        doc.add_heading(label[0], 1)
        doc.add_paragraph(clean(metadata["objective"]))
    doc.add_paragraph(f"{label[1]} · {project.video.name}")
    if metadata["prerequisites"].strip():
        doc.add_heading(label[2], 1)
        doc.add_paragraph(clean(metadata["prerequisites"]))
    doc.add_heading(label[3], 1)
    for index, step in enumerate(steps, 1):
        doc.add_heading(f"{index}. {clean(step['title'])}", 2)
        if options["times"]:
            doc.add_paragraph(f"{timestamp(step['start'])} – {timestamp(step['end'])}")
        if step["action"].strip():
            doc.add_paragraph(clean(step["action"]))
        for key, name in zip(("location", "parameters", "result", "pending"), label[4:]):
            if step[key].strip() and (key != "pending" or options["pending"]):
                paragraph = doc.add_paragraph()
                paragraph.add_run(f"{name} · ").bold = True
                paragraph.add_run(clean(step[key]))
        if options["images"]:
            for relative in step["images"]:
                image = project.path / relative
                with Image.open(image) as capture:
                    ratio = capture.width / capture.height
                doc.add_picture(str(image), width=Inches(min(6, ratio * 4.7)))
                if options["times"]:
                    for item in step["evidence"]:
                        if item.get("image") == relative:
                            doc.add_paragraph(timestamp(item["start"]), style="Caption")
                            break
    if metadata["checks"].strip():
        doc.add_heading(label[8], 1)
        doc.add_paragraph(clean(metadata["checks"]))
    doc.save(path)


def export(project, base, metadata, steps, options, job):
    base = Path(base)
    outputs = []
    pdf_error = None
    with TemporaryDirectory(prefix=".videoguide-", dir=base.parent) as temp:
        staging = Path(temp)
        docx = staging / f"{base.name}.docx"
        build_docx(project, metadata, steps, docx, options)
        if options["word"]:
            target = base.parent / docx.name
            os.replace(docx, target)
            outputs.append(target)
            docx = target
        if options["pdf"]:
            try:
                converter = executable("soffice", "office/App/libreoffice/program/soffice.com",
                                       "office/App/libreoffice/program/soffice.exe",
                                       "office/program/soffice.com", "office/program/soffice.exe")
                job.run([converter, f"-env:UserInstallation={(staging / 'profile').as_uri()}",
                         "--headless", "--convert-to", "pdf:writer_pdf_Export",
                         "--outdir", staging, docx], timeout=180)
                target = base.parent / f"{base.name}.pdf"
                os.replace(staging / target.name, target)
                outputs.append(target)
            except (OSError, RuntimeError) as error:
                pdf_error = str(error)
                if not options["word"]:
                    target = base.parent / docx.name
                    # A PDF-only export may be retrying an earlier export.
                    if not target.exists():
                        os.replace(docx, target)
                        outputs.append(target)
                    else:
                        from uuid import uuid4
                        recovered = base.parent / f"{base.name}-recuperado-{uuid4().hex[:8]}.docx"
                        os.replace(docx, recovered)
                        outputs.append(recovered)
    return outputs, pdf_error
