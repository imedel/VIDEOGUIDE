"""Extract observable screen transitions and desktop pointer positions."""

import re
from collections import defaultdict
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw


APPLICATIONS = (
    "ArcGIS Pro", "QGIS", "LibreOffice Calc", "LibreOffice Writer", "Microsoft Excel",
    "Microsoft Word", "PowerPoint", "Google Sheets", "Google Docs", "Visual Studio Code",
    "Photoshop", "Illustrator", "DaVinci Resolve", "OBS Studio", "Blender", "GIMP",
    "Inkscape", "Wikimedia Commons", "Wikipedia", "Wikidata", "GitHub", "AutoCAD",
)

FIELD = re.compile(r"^([^:=]{2,45})\s*[:=]\s*(\S.{0,80})$")


@lru_cache(maxsize=1)
def cursor_templates():
    # Match the arrow silhouette against both light and dark surfaces.
    outline = [(1, 0), (1, 27), (8, 21), (13, 33), (17, 31), (13, 21), (23, 21)]
    templates = []
    for foreground, stroke, background in ((20, 230, 215), (240, 20, 85)):
        glyph = Image.new("L", (25, 35), background)
        ImageDraw.Draw(glyph).polygon(outline, fill=foreground, outline=stroke, width=2)
        for height in (11, 15, 20, 26):
            size = (round(height * 25 / 35), height)
            templates.append(np.array(glyph.resize(size, Image.Resampling.BILINEAR)))
    return templates


def pointer_position(gray):
    width = min(gray.shape[1], 960)
    ratio = width / gray.shape[1]
    image = cv2.resize(gray, (width, round(gray.shape[0] * ratio)), interpolation=cv2.INTER_AREA)
    match = None
    for template in cursor_templates():
        if any(a > b for a, b in zip(template.shape, image.shape)):
            continue
        scores = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, point = cv2.minMaxLoc(scores)
        if score >= 0.83 and (match is None or score > match[0]):
            match = score, point
    if match is None:
        return None
    return [round(value / size, 4) for value, size in zip(match[1], image.shape[::-1])]


@lru_cache(maxsize=1)
def circle_axes():
    angles = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    return np.cos(angles), np.sin(angles)


def spotlight(gray):
    # Screencasts sometimes dim everything outside a circular highlight.
    # Require consistent radial contrast so normal UI circles are ignored.
    tiny = cv2.resize(gray, (384, round(gray.shape[0] * 384 / gray.shape[1])), interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(tiny, (5, 5), 1.2)
    circles = cv2.HoughCircles(blurred, cv2.HOUGH_GRADIENT, 1, 45, param1=95, param2=30,
                               minRadius=15, maxRadius=62)
    if circles is None:
        return None
    dx, dy = circle_axes()
    height, width = tiny.shape
    for x, y, radius in circles[0]:
        inner_x, outer_x = (np.round(x + (radius + delta) * dx).astype(int) for delta in (-4, 4))
        inner_y, outer_y = (np.round(y + (radius + delta) * dy).astype(int) for delta in (-4, 4))
        valid = ((outer_x >= 0) & (outer_x < width) & (outer_y >= 0) & (outer_y < height)
                 & (inner_x >= 0) & (inner_x < width) & (inner_y >= 0) & (inner_y < height))
        if valid.sum() < 22:
            continue
        delta = (tiny[inner_y[valid], inner_x[valid]].astype(int)
                 - tiny[outer_y[valid], outer_x[valid]])
        if np.mean(delta > 12) >= 0.74 and np.mean(delta) > 20:
            return [round(float(x / width), 4), round(float(y / height), 4)]
    return None


def inspect_screen(samples, job):
    cv2.setNumThreads(1)
    events = {}
    pointers = {}
    highlights = {}
    previous = None
    for index, (at, path) in enumerate(samples):
        job.checkpoint()
        gray = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE) if str(path).isascii() else None
        # The Windows OpenCV narrow file loader cannot open all Unicode paths.
        if gray is None:
            with Image.open(path) as image:
                gray = np.array(image.convert("L"))
        pointer = pointer_position(gray)
        highlight = spotlight(gray)
        if highlight:
            highlights[index] = highlight
        if pointer and (not highlight or distance(pointer, highlight) < 0.055):
            pointers[index] = pointer
        tiny = cv2.resize(gray, (384, 216), interpolation=cv2.INTER_AREA)
        if previous is not None:
            diff = cv2.absdiff(tiny, previous)
            mask = cv2.morphologyEx((diff > 27).astype("uint8"), cv2.MORPH_CLOSE,
                                   np.ones((3, 5), dtype=np.uint8))
            _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
            regions = [row for row in stats[1:] if row[4] >= 180 and min(row[2], row[3]) >= 5]
            if regions:
                x, y, w, h, area = max(regions, key=lambda row: row[4])
                events[index] = (float(area) / tiny.size,
                                 [float(x / 384), float(y / 216), float(w / 384), float(h / 216)])
        previous = tiny
    # Require nearby evidence for a stationary pointer or a motion sequence.
    reliable = {}
    for index, point in pointers.items():
        neighbors = [pointers[near] for near in (index - 2, index - 1, index + 1, index + 2)
                     if near in pointers]
        travel = [pointers[near] for near in range(max(0, index - 8), index + 9) if near in pointers]
        if (any(distance(point, neighbor) <= 0.20 for neighbor in neighbors)
                and (index in highlights or any(0.035 <= distance(point, other) <= 0.25 for other in travel))):
            reliable[index] = point
    return events, reliable, highlights


def distance(first, second):
    return sum((a - b) ** 2 for a, b in zip(first, second)) ** 0.5


def read_tsv(output, crop):
    rows = defaultdict(list)
    size = None
    for line in output.decode("utf-8", "replace").splitlines()[1:]:
        cells = line.split("\t", 11)
        if len(cells) != 12:
            continue
        try:
            level, page, block, para, line_no, _, x, y, w, h = map(int, cells[:10])
            conf = float(cells[10])
        except ValueError:
            continue
        if level == 1:
            size = w, h
        text = cells[11].strip()
        if level == 5 and conf >= 35 and text:
            rows[(page, block, para, line_no)].append((x, y, w, h, text))
    if not size or min(size) <= 0:
        return "", []
    offset_x, offset_y, end_x, end_y = crop or (0, 0, 1, 1)
    result = []
    for words in rows.values():
        x1 = min(word[0] for word in words) / size[0]
        y1 = min(word[1] for word in words) / size[1]
        x2 = max(word[0] + word[2] for word in words) / size[0]
        y2 = max(word[1] + word[3] for word in words) / size[1]
        result.append({"text": " ".join(word[4] for word in words),
                       "box": [offset_x + x1 * (end_x - offset_x), offset_y + y1 * (end_y - offset_y),
                               offset_x + x2 * (end_x - offset_x), offset_y + y2 * (end_y - offset_y)]})
    return "\n".join(row["text"] for row in result), result


CONTROL = re.compile(
    r"\b(edit|save|preview|open|select|apply|cancel|close|insert|add|next|browse|search|"
    r"preferences|settings|export|import|sign in|log in|watch|view|undo|"
    r"editar|guardar|vista previa|abrir|seleccionar|aplicar|cancelar|cerrar|añadir|aceptar|"
    r"ajustes|exportar|importar|buscar|ejecutar|"
    r"bearbeiten|beobachten|beobachtungsliste|speichern|vorschau|öffnen|"
    r"einstellungen|suchen|anmelden|abbrechen)\b", re.IGNORECASE,
)


def control_score(text):
    if not text or len(text) > 46 or len(text.split()) > 6 or not any(c.isalpha() for c in text):
        return 0
    return 2 if CONTROL.search(text) else 1


def near_label(point, rows):
    x, y = point

    def gap(row):
        left, top, right, bottom = row["box"]
        return distance(point, (min(max(x, left), right), min(max(y, top), bottom)))

    candidates = [row for row in rows if control_score(row["text"]) and gap(row) <= 0.035]
    row = min(candidates, key=lambda row: (gap(row) - 0.015 * control_score(row["text"])),
              default=None)
    return row["text"] if row and (control_score(row["text"]) > 1 or gap(row) <= 0.012) else ""


def software_name(screens):
    for frame in screens:
        top = [line["text"] for line in frame.get("lines", []) if line["box"][1] <= 0.30]
        text = "\n".join(top or frame["text"].splitlines()[:8])
        for name in APPLICATIONS:
            if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE):
                return name
    return ""


def screen_fields(frame, changed):
    pairs = visible_fields(changed)
    rows = frame.get("lines", [])
    for label in rows:
        text = label["text"].strip()
        if (not text.endswith(":") or len(text) > 40 or text not in changed
                or sum(character.isalpha() for character in text) < 2):
            continue
        _, top, right, bottom = label["box"]
        candidates = [row for row in rows
                      if right <= row["box"][0] <= right + .28
                      and abs((top + bottom) - (row["box"][1] + row["box"][3])) <= .035
                      and re.fullmatch(r"[+-]?\d[\d.,]*(?:\s*[%°A-Za-z²³/]{1,14})?", row["text"])]
        if candidates:
            nearest = min(candidates, key=lambda row: row["box"][0])
            pairs.append(f"{text} {nearest['text']}")
    return list(dict.fromkeys(pairs))[:5]


def visible_fields(lines):
    pairs = []
    for text in lines:
        match = FIELD.fullmatch(text.strip())
        if (match and len(match[2]) <= 70 and re.search(r"\d", match[2])
                and sum(character.isalpha() for character in match[1]) >= 2 and not match[2].startswith(("//", "/"))
                and match[1].casefold() not in ("http", "https", "ftp", "file")):
            pairs.append(f"{match[1].strip()}: {match[2]}")
    return list(dict.fromkeys(pairs))[:5]
