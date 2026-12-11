import os
import re
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.shared import Inches, Pt
from PIL import Image, ImageDraw, ImageOps

from .analysis import capture, probe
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


def normalized_capture(path, pointer=None):
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((1600, 1200), Image.Resampling.LANCZOS)
        image = image.convert("RGB")
        if pointer:
            x, y = (round(value * extent) for value, extent in zip(pointer, image.size))
            radius = max(8, round(min(image.size) / 42))
            bounds = (x - radius, y - radius, x + radius, y + radius)
            marker = ImageDraw.Draw(image)
            marker.ellipse(bounds, outline="white", width=5)
            marker.ellipse(bounds, outline="#ad2020", width=3)
        stream = BytesIO()
        image.save(stream, format="JPEG", quality=88, dpi=(110, 110))
        stream.seek(0)
        return stream, min(6, image.width / image.height * 4.7)


def add_captures(doc, project, step, index, options, job, staging, warn):
    captures = {item["image"]: item for item in step.get("evidence", []) if item.get("image")}
    for position, relative in enumerate(dict.fromkeys(step.get("images") or []), 1):
        record = captures.get(relative, {})
        at = record.get("start", step["start"])
        try:
            image = (project.path / relative).resolve()
            if not image.is_relative_to(project.path):
                raise ValueError("La captura apunta fuera de la carpeta del proyecto.")
            stream, width = normalized_capture(image, record.get("pointer"))
        except (OSError, ValueError, TypeError, Image.DecompressionBombError) as error:
            try:
                info = project.get("probe") or probe(project.video, job)
                replacement = staging / f"captura-{index}-{position}.jpg"
                capture(project.video, info["video_index"], at, replacement, job, width=1280)
                stream, width = normalized_capture(replacement)
            except (OSError, ValueError, RuntimeError, TypeError, Image.DecompressionBombError) as recovery:
                warn(f"Paso {index}, captura {position} ({timestamp(at)}) · "
                     f"{str(error) or type(error).__name__}. "
                     f"No se pudo recuperar del vídeo · {str(recovery) or type(recovery).__name__}.")
                continue
        doc.add_picture(stream, width=Inches(width))
        if options["times"] and record:
            doc.add_paragraph(timestamp(at), style="Caption")


def build_docx(project, metadata, steps, path, options, job, warn):
    label = LABELS[options["language"]]
    doc = Document()
    doc.core_properties.title = clean(metadata["title"])
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(clean(metadata["title"]), 0)
    software = clean(metadata.get("software", "")) or next(
        (clean(step["software"]) for step in steps if step.get("software")), "")
    software_label = "Software"
    if software:
        paragraph = doc.add_paragraph()
        paragraph.add_run(f"{software_label} · ").bold = True
        paragraph.add_run(software)
    if metadata["objective"].strip():
        doc.add_heading(label[0], 1)
        doc.add_paragraph(clean(metadata["objective"]))
    doc.add_paragraph(f"{label[1]} · {clean(project.video.name)}")
    if metadata["prerequisites"].strip():
        doc.add_heading(label[2], 1)
        doc.add_paragraph(clean(metadata["prerequisites"]))
    doc.add_heading(label[3], 1)
    actionable = [step for step in steps if any(step.get(key, "").strip()
                                               for key in ("action", "parameters", "result"))]
    for index, step in enumerate(actionable or steps, 1):
        doc.add_heading(f"{index}. {clean(step['title'])}", 2)
        if options["times"]:
            doc.add_paragraph(f"{timestamp(step['start'])} – {timestamp(step['end'])}")
        if step["action"].strip():
            doc.add_paragraph(clean(step["action"]))
        for key, name in zip(("location", "parameters", "result", "pending"), label[4:]):
            if step[key].strip() and (key != "pending" or options.get("pending", False)):
                paragraph = doc.add_paragraph()
                paragraph.add_run(f"{name} · ").bold = True
                paragraph.add_run(clean(step[key]))
        if options["images"]:
            add_captures(doc, project, step, index, options, job, Path(path).parent, warn)
    if metadata["checks"].strip():
        doc.add_heading(label[8], 1)
        doc.add_paragraph(clean(metadata["checks"]))
    doc.save(path)


def export(project, base, metadata, steps, options, job, *, warn=lambda message: None):
    base = Path(base)
    outputs = []
    pdf_error = None
    with TemporaryDirectory(prefix=".videoguide-", dir=base.parent) as temp:
        staging = Path(temp)
        docx = staging / f"{base.name}.docx"
        build_docx(project, metadata, steps, docx, options, job, warn)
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
                pdf_error = str(error) or type(error).__name__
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
