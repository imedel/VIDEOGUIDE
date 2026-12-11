import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


def timestamp(seconds):
    millis = round(seconds * 1000)
    minutes, millis = divmod(millis, 60_000)
    hours, minutes = divmod(minutes, 60)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}.{millis:03}"


class Project:
    def __init__(self, path):
        self.path = Path(path).resolve()
        if not (self.path / "proyecto.sqlite3").is_file():
            raise ValueError("La carpeta no contiene un proyecto de Vídeo a Guía.")

    @classmethod
    def create(cls, path, video):
        path = Path(path).resolve()
        path.mkdir()
        with closing(sqlite3.connect(path / "proyecto.sqlite3")) as db, db:
            db.executescript("""
                CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE batches (
                    run TEXT NOT NULL, start REAL NOT NULL, data TEXT NOT NULL,
                    PRIMARY KEY (run, start)
                );
                CREATE TABLE guide (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
            """)
        project = cls(path)
        project.set("video", str(Path(video).resolve()))
        project.set("document", {
            "title": Path(video).stem, "objective": "", "prerequisites": "", "checks": ""
        })
        return project

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path / "proyecto.sqlite3", timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as db:
            db.execute("REPLACE INTO metadata VALUES (?, ?)", (key, json.dumps(value)))

    @property
    def video(self):
        return Path(self.get("video"))

    def batch(self, run, start):
        with self.connect() as db:
            row = db.execute(
                "SELECT data FROM batches WHERE run=? AND start=?", (run, start)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save_batch(self, run, start, steps):
        with self.connect() as db:
            db.execute("REPLACE INTO batches VALUES (?, ?, ?)", (run, start, json.dumps(steps)))

    def guide(self):
        with self.connect() as db:
            row = db.execute("SELECT data FROM guide WHERE id=1").fetchone()
        return json.loads(row[0]) if row else []

    def save_guide(self, steps, language=None):
        with self.connect() as db:
            db.execute("REPLACE INTO guide VALUES (1, ?)", (json.dumps(steps),))
            if language:
                db.execute("REPLACE INTO metadata VALUES ('guide_language', ?)", (json.dumps(language),))


def evidence_between(step, start, end):
    return [item for item in step["evidence"] if
            (start <= item["start"] < end or
             item["start"] < end and item["end"] > start)]


def slice_step(step, start, end):
    evidence = evidence_between(step, start, end)
    frames = [item["image"] for item in evidence if item.get("image")]
    return {**step, "start": start, "end": end, "evidence": evidence,
            "images": [image for image in step["images"] if image in frames] or frames[:1],
            "pending": "\n".join(filter(None, (step["pending"],
                "Comprueba la redacción y los parámetros después de ajustar el intervalo.")))}


def replace_interval(steps, start, end, new_steps):
    remaining = []
    for step in steps:
        if step["end"] <= start or step["start"] >= end:
            remaining.append(step)
            continue
        if step["start"] < start:
            remaining.append(slice_step(step, step["start"], start))
        if step["end"] > end:
            remaining.append(slice_step(step, end, step["end"]))
    return sorted(remaining + new_steps, key=lambda step: step["start"])
