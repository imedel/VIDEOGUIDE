import math
import queue
import re
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font, messagebox, simpledialog, ttk
from uuid import uuid4

from PIL import Image, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

from .analysis import analyze, capture, evidence, probe, vision_resources, voice_resources
from .export import export
from .project import Project, replace_interval, slice_step, timestamp
from .tools import ENGINE_ROOT, Cancelled, Job, ffplay


FIELDS = [("title", "Título"), ("action", "Acción"), ("location", "Ubicación"),
          ("parameters", "Parámetros"), ("result", "Resultado"), ("pending", "Por verificar")]
DOCUMENT = [("title", "Título"), ("software", "Software"), ("objective", "Objetivo"), ("prerequisites", "Requisitos previos"),
            ("checks", "Comprobación final")]
VIDEOS = [("Vídeo", "*.mp4 *.mkv *.mov *.webm"), ("Todos los archivos", "*")]
AUDIO_MODES = {
    "Detectar": "auto",
    "Con narración": "speech",
    "Sin audio": "silent",
    "Música / sin narración": "music",
}
PALETTES = {
    False: dict(bg="#eaf0f3", surface="#ffffff", button="#e0e9ed", ink="#14323d",
                muted="#496470", accent="#00695e", hover="#00564d", border="#b9c9cf",
                selected="#c5e5e0", pending="#805116"),
    True: dict(bg="#172229", surface="#202e37", button="#293b45", ink="#e9f1f3",
               muted="#adc3cc", accent="#08786d", hover="#05685e", border="#445964",
               selected="#315753", pending="#ffd191"),
}


def parse_time(value):
    parts = value.strip().replace(",", ".").split(":")
    if len(parts) > 3 or not all(re.fullmatch(r"\d+(?:\.\d+)?", part) for part in parts):
        raise ValueError("Escribe segundos o una marca HH:MM:SS.")
    result = sum(float(part) * 60 ** offset for offset, part in enumerate(reversed(parts)))
    if not math.isfinite(result):
        raise ValueError("La marca de tiempo debe ser finita.")
    return result


class Form(simpledialog.Dialog):
    def __init__(self, parent, title, labels, values):
        self.labels, self.values = labels, values
        super().__init__(parent, title)

    def body(self, master):
        self.inputs = {}
        master.columnconfigure(0, weight=1)
        for row, (key, label) in enumerate(self.labels):
            ttk.Label(master, text=label).grid(row=row * 2, column=0, sticky="w", pady=(8, 2))
            field = tk.Text(master, width=70, height=2 if key != "action" else 4,
                            wrap="word", relief="solid", borderwidth=1)
            field.insert("1.0", self.values.get(key, ""))
            field.grid(row=row * 2 + 1, column=0, sticky="ew")
            self.inputs[key] = field
        return next(iter(self.inputs.values()))

    def apply(self):
        self.result = {key: value.get("1.0", "end-1c").strip() for key, value in self.inputs.items()}


class Root(TkinterDnD.Tk):
    def __init__(self):
        try:
            super().__init__()
        except RuntimeError as error:
            if str(error) != "Unable to load tkdnd library.":
                raise
            self.TkdndVersion = None


class App:
    def __init__(self, root):
        self.root = root
        root.title("Vídeo a Guía")
        root.geometry("1220x820")
        root.minsize(1000, 710)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.night = tk.BooleanVar(value=False)
        self.analysis_started = None
        self.project = None
        self.job = None
        self.player = None
        self.preview_job = None
        self.preview_id = 0
        self.duration = 0
        self.guide = []
        self.rows = []
        self.events = queue.Queue()
        start_hint = ("Selecciona o arrastra un vídeo para comenzar." if root.TkdndVersion
                      else "Selecciona un vídeo para comenzar.")
        self.status = tk.StringVar(value=start_hint)
        self.source = tk.StringVar(value="Sin vídeo seleccionado")
        self.at = tk.StringVar(value="0")
        self.range_start = tk.StringVar(value="0")
        self.range_end = tk.StringVar()
        self.language = tk.StringVar(value="es")
        self.detail = tk.StringVar(value="normal")
        self.kind = tk.StringVar(value="screen")
        self.ocr = tk.StringVar(value="spa+eng" if (ENGINE_ROOT / "ocr/tessdata/spa.traineddata").is_file() else "eng")
        self.audio = tk.StringVar(value="Detectar")
        self.voice = tk.StringVar(value="auto")
        self.vision = tk.StringVar(value="auto")
        self.progress_value = tk.DoubleVar(value=0)
        self.progress_label = tk.StringVar(value="")
        self.pending_first = tk.BooleanVar(value=True)
        self.gpu = tk.BooleanVar(value=False)
        self.crop = tk.StringVar()
        self.build()
        root.after(100, self.poll)

    @staticmethod
    def default_profile(resolver, profiles):
        for profile in profiles:
            try:
                resolver(profile)
                return profile
            except (ValueError, RuntimeError):
                continue
        return "off"

    def apply_theme(self):
        palette = PALETTES[self.night.get()]
        style = ttk.Style(self.root)
        style.configure(".", background=palette["bg"], foreground=palette["ink"],
                        bordercolor=palette["border"], lightcolor=palette["border"],
                        darkcolor=palette["border"], troughcolor=palette["bg"],
                        selectbackground=palette["selected"], selectforeground=palette["ink"],
                        fieldbackground=palette["surface"], arrowcolor=palette["ink"],
                        insertcolor=palette["ink"])
        style.configure("Muted.TLabel", foreground=palette["muted"])
        style.configure("TButton", background=palette["button"])
        style.map("TButton", background=[("active", palette["selected"])])
        style.configure("Primary.TButton", background=palette["accent"], foreground="white")
        style.map("Primary.TButton", background=[("active", palette["hover"])])
        style.configure("Treeview", background=palette["surface"], fieldbackground=palette["surface"])
        style.map("Treeview", background=[("selected", palette["selected"])],
                  foreground=[("selected", palette["ink"])])
        style.configure("Treeview.Heading", background=palette["button"])
        style.map("Treeview.Heading", background=[("active", palette["selected"])])
        style.map("TCombobox", fieldbackground=[("readonly", palette["surface"])],
                  foreground=[("readonly", palette["ink"]), ("disabled", palette["muted"])])
        style.configure("Horizontal.TProgressbar", background=palette["accent"],
                        lightcolor=palette["accent"], darkcolor=palette["accent"])
        self.root.configure(background=palette["bg"])
        for widget_class in ("Text", "Listbox"):
            for option, color in (("background", "surface"), ("foreground", "ink"),
                                  ("selectBackground", "selected"), ("selectForeground", "ink")):
                self.root.option_add(f"*{widget_class}.{option}", palette[color])
        self.root.option_add("*Text.insertBackground", palette["ink"])
        self.root.option_add("*Toplevel.background", palette["bg"])
        # Tk's combobox popup is a native Tk listbox created separately from ttk.
        for menu in self.menus:
            popup = self.root.tk.call("ttk::combobox::PopdownWindow", str(menu))
            self.root.tk.call(f"{popup}.f.l", "configure",
                              "-background", palette["surface"], "-foreground", palette["ink"],
                              "-selectbackground", palette["selected"], "-selectforeground", palette["ink"])
        self.notes.configure(background=palette["surface"], foreground=palette["ink"],
                             selectbackground=palette["selected"], selectforeground=palette["ink"])
        self.tree.tag_configure("pending", foreground=palette["pending"])

    def update_audio_controls(self, event=None):
        no_track = self.project is not None and self.info["audio_index"] is None
        enabled = AUDIO_MODES[self.audio.get()] not in ("silent", "music") and not no_track
        self.voice_menu.configure(state="readonly" if enabled else "disabled")

    def build(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        face = font.nametofont("TkDefaultFont", root=self.root).actual("family")
        style.configure(".", font=(face, 10))
        style.configure("TButton", padding=(9, 5))
        style.configure("Primary.TButton", padding=(13, 6))
        style.configure("Treeview", rowheight=27)
        self.menus = []
        shell = ttk.Frame(self.root, padding=(22, 14))
        shell.pack(fill="both", expand=True)
        header = ttk.Frame(shell)
        header.pack(fill="x")
        ttk.Label(header, text="Vídeo a Guía", font=(face, 23, "bold")).pack(side="left")
        ttk.Checkbutton(header, text="Modo noche", variable=self.night,
                        command=self.apply_theme).pack(side="right", padx=(12, 0))
        self.button(header, "Abrir proyecto", self.open_project).pack(side="right", padx=(8, 0))
        self.button(header, "Nuevo vídeo", self.new_project, primary=True).pack(side="right")
        source = ttk.Label(shell, textvariable=self.source, style="Muted.TLabel", padding=(0, 4))
        source.pack(fill="x")
        if self.root.TkdndVersion:
            for widget in (self.root, source):
                widget.drop_target_register(DND_FILES)
                widget.dnd_bind("<<Drop>>", self.drop)

        config = ttk.LabelFrame(shell, text="Análisis", padding=(9, 6))
        config.pack(fill="x", pady=(4, 9))
        fields = [
            ("Idioma de salida", self.language, ("es", "en")),
            ("Tipo", self.kind, ("screen", "camera")),
            ("Detalle", self.detail, ("low", "normal", "high")),
            ("Idioma OCR", self.ocr, ("spa+eng", "spa", "eng", "off")),
            ("Whisper", self.voice, ("auto", "off", "large-v3-turbo", "large-v3")),
            ("Visión", self.vision, ("auto", "off", "4b", "8b")),
            ("Audio", self.audio, tuple(AUDIO_MODES)),
        ]
        for index, (label, variable, values) in enumerate(fields):
            row, col = divmod(index, 4)
            ttk.Label(config, text=label).grid(row=row, column=col * 2, padx=(0, 4), pady=2, sticky="w")
            menu = ttk.Combobox(config, width=max(7, len(max(values, key=len))), values=values,
                                textvariable=variable, state="readonly")
            menu.grid(row=row, column=col * 2 + 1, padx=(0, 12), sticky="w")
            self.menus.append(menu)
            if variable is self.audio:
                menu.bind("<<ComboboxSelected>>", self.update_audio_controls)
            if variable is self.voice:
                self.voice_menu = menu
        ttk.Checkbutton(config, text="GPU si disponible", variable=self.gpu).grid(
            row=1, column=6, columnspan=2, sticky="w")
        settings = ttk.Frame(config)
        settings.grid(row=2, column=0, columnspan=8, sticky="ew", pady=(8, 0))
        ttk.Label(settings, text="Desde / hasta").pack(side="left", padx=(0, 6))
        for value in (self.range_start, self.range_end):
            ttk.Entry(settings, width=12, textvariable=value).pack(side="left", padx=(0, 6))
        ttk.Label(settings, text="Recorte OCR (%)").pack(side="left", padx=(8, 6))
        ttk.Entry(settings, width=16, textvariable=self.crop).pack(side="left")
        self.button(settings, "Analizar / retomar", self.start_analysis, primary=True).pack(side="right")
        self.button(settings, "Pausar / continuar", self.pause).pack(side="right", padx=6)
        self.button(settings, "Cancelar", self.cancel).pack(side="right")

        split = ttk.Panedwindow(shell, orient="horizontal")
        split.pack(fill="both", expand=True)
        left = ttk.Frame(split, padding=(0, 0, 11, 0))
        right = ttk.Frame(split, padding=(10, 0, 0, 0))
        split.add(left, weight=6)
        split.add(right, weight=5)
        ttk.Label(left, text="Vídeo y capturas", font=(face, 13, "bold")).pack(anchor="w", pady=(0, 5))
        self.canvas = tk.Canvas(left, background="#102b35", highlightthickness=0, height=240)
        self.canvas.pack(fill="both", expand=True)
        self.canvas_text = self.canvas.create_text(15, 15, anchor="nw", text="Abre un vídeo o proyecto.",
                                                   fill="white", font=(face, 12))
        self.slider = ttk.Scale(left, from_=0, to=1, command=self.slider_moved)
        self.slider.pack(fill="x", pady=(6, 3))
        self.slider.bind("<ButtonRelease-1>", lambda event: self.seek())
        self.slider.bind("<KeyRelease>", lambda event: self.seek())
        controls = ttk.Frame(left)
        controls.pack(fill="x", pady=(0, 5))
        at = ttk.Entry(controls, width=14, textvariable=self.at)
        at.pack(side="left")
        at.bind("<Return>", lambda event: self.seek(update_slider=True))
        self.button(controls, "Ir", lambda: self.seek(update_slider=True)).pack(side="left", padx=3)
        self.button(controls, "Reproducir tramo", self.play).pack(side="left", padx=3)
        self.button(controls, "Añadir captura", self.manual_capture).pack(side="left", padx=3)

        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(0, 5))
        ttk.Label(bar, text="Guía", font=(face, 13, "bold")).pack(side="left")
        ttk.Checkbutton(bar, text="Pendientes primero", variable=self.pending_first,
                        command=self.refresh).pack(side="right")
        table = ttk.Frame(right)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("time", "title"), show="headings", height=7,
                                 selectmode="browse")
        self.tree.heading("time", text="Inicio")
        self.tree.heading("title", text="Paso")
        self.tree.column("time", width=104, stretch=False)
        self.tree.column("title", width=295)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", expand=True, fill="both")
        scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self.select)
        self.tree.bind("<Double-1>", lambda event: self.edit())
        actions = ttk.Frame(right)
        actions.pack(fill="x", pady=6)
        self.button(actions, "Editar", self.edit).pack(side="left")
        self.button(actions, "Dividir", self.split_step).pack(side="left", padx=4)
        self.button(actions, "Unir con el siguiente", self.merge).pack(side="left")
        self.button(actions, "Documento", self.document).pack(side="right")
        ttk.Label(right, text="Evidencia del paso", font=(face, 11, "bold")).pack(anchor="w")
        self.evidence_list = ttk.Combobox(right, state="readonly")
        self.evidence_list.pack(fill="x", pady=4)
        self.evidence_list.bind("<<ComboboxSelected>>", self.show_evidence)
        self.menus.append(self.evidence_list)
        self.notes = tk.Text(right, wrap="word", height=6, font=(face, 10),
                             relief="flat", padx=8, pady=6)
        self.notes.pack(fill="both", expand=True)
        self.notes.configure(state="disabled")
        foot = ttk.Frame(shell)
        foot.pack(fill="x", pady=(12, 0))
        self.button(foot, "Exportar Word / PDF", self.export_dialog, primary=True).pack(side="right")
        self.progress = ttk.Progressbar(foot, mode="determinate", length=150, variable=self.progress_value)
        self.progress.pack(side="left")
        ttk.Label(foot, textvariable=self.progress_label, width=17).pack(side="left", padx=(8, 5))
        ttk.Label(foot, textvariable=self.status, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        self.apply_theme()

    @staticmethod
    def button(parent, label, action, primary=False):
        return ttk.Button(parent, text=label, command=action,
                          style="Primary.TButton" if primary else "TButton")

    def error(self, error):
        messagebox.showerror("Vídeo a Guía", str(error).strip() or
                             f"No se pudo completar la operación ({type(error).__name__}).",
                             parent=self.root)

    def ready(self):
        return self.project is not None and self.job is None

    def drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        if paths:
            self.new_project(paths[0])

    def new_project(self, selected=None):
        if self.job:
            return
        selected = selected or filedialog.askopenfilename(parent=self.root, filetypes=VIDEOS)
        if not selected:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Carpeta donde guardar el proyecto")
        if not folder:
            return
        title = simpledialog.askstring("Nuevo proyecto", "Nombre de la carpeta del proyecto",
                                       initialvalue=Path(selected).stem, parent=self.root)
        if not title:
            return
        if title in (".", "..") or re.search(r'[<>:"/\\|?*]', title):
            self.error("Introduce un nombre de carpeta válido.")
            return
        try:
            info = probe(selected, Job())
            project = Project.create(Path(folder) / (title + ".vgproj"), selected)
            self.load_project(project, info)
        except (OSError, ValueError, RuntimeError) as error:
            self.error(error)

    def open_project(self):
        if self.job:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Selecciona la carpeta .vgproj")
        if folder:
            try:
                self.load_project(Project(folder))
            except (OSError, ValueError, RuntimeError) as error:
                self.error(error)

    def load_project(self, project, info=None):
        if not project.video.is_file():
            raise ValueError(f"No se encontró el vídeo original.\n{project.video}")
        info = info or probe(project.video, Job())
        self.stop_player()
        self.project = project
        self.info = info
        self.duration = info["duration"]
        self.guide = project.guide()
        self.source.set(f"{project.video.name}  ·  {timestamp(self.duration)}  ·  {project.path.name}")
        self.slider.configure(to=self.duration)
        config = project.get("analysis_settings") or {}
        for key in ("language", "kind", "detail", "ocr", "voice", "vision"):
            if key in config:
                getattr(self, key).set(config[key])
        audio_mode = config.get("audio_mode", "silent" if info["audio_index"] is None else "auto")
        self.audio.set(next(label for label, mode in AUDIO_MODES.items() if mode == audio_mode))
        self.update_audio_controls()
        self.progress_value.set(0)
        self.progress_label.set("")
        self.gpu.set(config.get("gpu", False))
        self.crop.set(",".join(f"{part * 100:g}" for part in config.get("crop") or []))
        self.range_start.set(str(config.get("start", 0)))
        self.range_end.set(str(min(config.get("end", self.duration), self.duration)))
        self.status.set("Proyecto abierto.")
        self.refresh()
        if not self.guide:
            self.seek_time(0)

    def run_job(self, worker, complete, initial, *, analysis=False):
        self.job = Job()
        self.status.set(initial)
        self.progress_value.set(0)
        self.progress_label.set("")
        self.analysis_started = time.monotonic() if analysis else None
        self.progress.configure(mode="determinate" if analysis else "indeterminate")
        if not analysis:
            self.progress.start(12)

        def run():
            try:
                result = worker(self.job)
                self.events.put(("done", complete, result))
            except Cancelled:
                self.events.put(("cancelled",))
            except Exception as error:
                self.events.put(("error", error))

        threading.Thread(target=run, daemon=True).start()

    def poll(self):
        while True:
            try:
                kind, *payload = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "status":
                self.status.set(payload[0])
            elif kind == "analysis_progress":
                percent, stage = payload
                self.progress_value.set(percent)
                if self.job and not self.job.paused.is_set():
                    self.status.set(stage)
            elif kind == "preview":
                if payload[0] == self.preview_id:
                    self.show_image(payload[1])
            elif kind == "preview_error":
                if payload[0] == self.preview_id:
                    self.canvas.itemconfigure(self.canvas_text, text="Vista previa no disponible.")
                    self.canvas.delete("photo")
            else:
                if self.analysis_started is not None:
                    self.show_analysis_progress()
                    self.analysis_started = None
                else:
                    self.progress.stop()
                    self.progress_value.set(0)
                self.job = None
                if kind == "done":
                    complete, result = payload
                    try:
                        complete(result)
                    except (ValueError, OSError, RuntimeError) as error:
                        self.error(error)
                elif kind == "cancelled":
                    self.status.set("Cancelado. Puedes retomar con el mismo intervalo y ajustes.")
                else:
                    self.status.set("La operación se interrumpió.")
                    self.error(payload[0])
        if self.analysis_started is not None:
            self.show_analysis_progress()
        self.root.after(100, self.poll)

    def show_analysis_progress(self):
        elapsed = int(time.monotonic() - self.analysis_started)
        minutes, seconds = divmod(elapsed, 60)
        self.progress_label.set(f"{int(self.progress_value.get())}%  ·  {minutes:02}:{seconds:02}")

    def start_analysis(self):
        if not self.ready():
            return
        try:
            start, end = parse_time(self.range_start.get()), min(parse_time(self.range_end.get()), self.duration)
            if not 0 <= start < end:
                raise ValueError("El intervalo debe tener un inicio menor que el fin del vídeo.")
            crop = [float(part.strip()) / 100 for part in self.crop.get().split(",")] if self.crop.get().strip() else None
            if crop and (len(crop) != 4 or not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1)):
                raise ValueError("Recorte OCR: introduce izquierda,arriba,derecha,abajo en porcentajes. Ejemplo: 10,20,90,80.")
            config = {key: getattr(self, key).get() for key in
                      ("language", "kind", "detail", "ocr", "voice", "vision")}
            config.update(start=start, end=end, crop=crop, gpu=self.gpu.get(),
                          audio_mode=AUDIO_MODES[self.audio.get()])
        except ValueError as error:
            self.error(error)
            return
        project = self.project
        project.set("analysis_settings", config)
        effective = {**config, "vision_auto": config["vision"] == "auto"}
        if config["audio_mode"] in ("silent", "music") or self.info["audio_index"] is None:
            effective["voice"] = "off"
        elif config["voice"] == "auto":
            effective["voice"] = self.default_profile(voice_resources, ("large-v3-turbo", "large-v3"))
        if config["vision"] == "auto":
            effective["vision"] = self.default_profile(vision_resources, ("4b", "8b"))
        self.run_job(
            lambda job: analyze(project, effective, job, progress=lambda percent, stage:
                                self.events.put(("analysis_progress", percent, stage))),
            lambda result: self.apply_analysis(config, result), "Inspeccionando vídeo…", analysis=True,
        )

    def apply_analysis(self, config, steps):
        old = [step for step in self.guide if step["start"] < config["end"] and step["end"] > config["start"]]
        if old and not self.compare(old, steps):
            self.status.set("Se conservó la guía. El análisis alternativo está guardado.")
            return
        self.guide = replace_interval(self.guide, config["start"], config["end"], steps)
        self.save(language=config["language"])
        count = len(self.guide)
        label = "paso" if count == 1 else "pasos"
        if any(step.get("vision_state") == "fallback" for step in steps):
            self.status.set(f"Análisis completo · {count} {label}. Se conservó la evidencia tras un fallo de visión.")
        else:
            self.status.set(f"Análisis completo · {count} {label} para revisar.")

    def compare(self, old, new):
        window = tk.Toplevel(self.root)
        window.title("Comparar el intervalo")
        window.geometry("990x490")
        window.transient(self.root)
        accepted = tk.BooleanVar(value=False)

        def accept():
            accepted.set(True)
            window.destroy()

        split = ttk.Panedwindow(window, orient="horizontal")
        split.pack(fill="both", expand=True, padx=12, pady=10)
        for name, steps in (("Guía actual", old), ("Nuevo análisis", new)):
            section = ttk.Frame(split, padding=8)
            split.add(section, weight=1)
            ttk.Label(section, text=name, font="TkHeadingFont").pack(anchor="w")
            panel = tk.Text(section, wrap="word", width=35, padx=8, pady=8)
            panel.pack(side="left", fill="both", expand=True)
            bar = ttk.Scrollbar(section, command=panel.yview)
            bar.pack(side="right", fill="y")
            panel.configure(yscrollcommand=bar.set)
            for step in steps:
                panel.insert("end", f"{timestamp(step['start'])} – {timestamp(step['end'])}\n"
                             + "\n".join(step[key] for key, _ in FIELDS if step[key]) + "\n")
                for record in step["evidence"]:
                    if record["text"]:
                        panel.insert("end", f"{record['kind']} · {record['text']}\n")
                panel.insert("end", "\n")
            panel.configure(state="disabled")
        buttons = ttk.Frame(window, padding=(12, 0, 12, 10))
        buttons.pack(fill="x")
        self.button(buttons, "Sustituir el intervalo", accept, primary=True).pack(side="right")
        self.button(buttons, "Conservar la guía", window.destroy).pack(side="right", padx=8)
        window.grab_set()
        self.root.wait_window(window)
        return accepted.get()

    def pause(self):
        if self.job:
            if self.job.paused.is_set():
                self.job.paused.clear()
                self.status.set("Continuando…")
            else:
                self.job.paused.set()
                self.status.set("Pausa solicitada para el siguiente punto de control.")

    def cancel(self):
        if self.job:
            self.job.cancel.set()

    def refresh(self, selected=None):
        if selected is None:
            selected = self.selected_index()
        self.rows = list(range(len(self.guide)))
        if self.pending_first.get():
            self.rows.sort(key=lambda i: not self.guide[i]["pending"].strip())
        self.tree.delete(*self.tree.get_children())
        for index in self.rows:
            step = self.guide[index]
            tag = "pending" if step["pending"].strip() else ""
            self.tree.insert("", "end", iid=str(index), tags=(tag,), values=(
                timestamp(step["start"]), f"{index + 1}. {step['title']}"
            ))
        if self.rows:
            target = str(selected if selected in self.rows else self.rows[0])
            self.tree.selection_set(target)
            self.tree.see(target)
        else:
            self.evidence_list.set("")
            self.evidence_list.configure(values=())
            self.set_notes("")

    def save(self, selected=None, language=None):
        self.project.save_guide(self.guide, language)
        self.refresh(selected)

    def selected_index(self):
        chosen = self.tree.selection()
        return int(chosen[0]) if chosen else None

    def current_step(self):
        index = self.selected_index()
        return self.guide[index] if index is not None else None

    def set_notes(self, text):
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", text)
        self.notes.configure(state="disabled")

    def select(self, event=None):
        step = self.current_step()
        if step is None:
            return
        self.evidence_list.configure(values=[
            f"{timestamp(item['start'])} · {item['kind']}" for item in step["evidence"]
        ])
        self.evidence_list.set("")
        overview = [f"{timestamp(step['start'])} – {timestamp(step['end'])}", step.get("audio", "")]
        overview.extend(f"{label} · {step[key]}" for key, label in FIELDS[1:] if step[key])
        self.set_notes("\n\n".join(filter(None, overview)))
        self.seek_time(step["start"])

    def show_evidence(self, event=None):
        step = self.current_step()
        selected = self.evidence_list.current()
        if step is None or selected < 0:
            return
        item = step["evidence"][selected]
        self.set_notes(f"{item['kind']} · {timestamp(item['start'])} – {timestamp(item['end'])}\n\n"
                       + (item["text"] or "Sin texto reconocido."))
        if item.get("image"):
            self.invalidate_preview()
            self.slider.set(item["start"])
            self.at.set(timestamp(item["start"]))
            try:
                with Image.open(self.project.path / item["image"]) as image:
                    self.show_image(image.copy())
            except OSError as error:
                self.error(error)
        else:
            self.seek_time(item["start"])

    def slider_moved(self, value):
        self.at.set(timestamp(float(value)))

    def seek(self, update_slider=False):
        if self.project is None:
            return
        try:
            self.seek_time(parse_time(self.at.get()) if update_slider else self.slider.get())
        except ValueError as error:
            self.error(error)

    def invalidate_preview(self):
        if self.preview_job:
            self.preview_job.cancel.set()
        self.preview_id += 1

    def seek_time(self, at):
        self.invalidate_preview()
        at = min(max(0, at), max(0, self.duration - 0.001))
        self.slider.set(at)
        self.at.set(timestamp(at))
        job = self.preview_job = Job()
        identity = self.preview_id
        video, index = self.project.video, self.info["video_index"]

        def render():
            try:
                with tempfile.TemporaryDirectory() as folder:
                    output = Path(folder) / "preview.jpg"
                    capture(video, index, at, output, job, width=900)
                    with Image.open(output) as image:
                        self.events.put(("preview", identity, image.copy()))
            except Cancelled:
                return
            except (OSError, RuntimeError, ValueError):
                self.events.put(("preview_error", identity))

        threading.Thread(target=render, daemon=True).start()

    def show_image(self, image):
        image.thumbnail((max(64, self.canvas.winfo_width() - 8), max(64, self.canvas.winfo_height() - 8)))
        self.photo = ImageTk.PhotoImage(image)
        self.canvas.delete("photo")
        self.canvas.itemconfigure(self.canvas_text, text="")
        self.canvas.create_image(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                 image=self.photo, tags="photo")

    def stop_player(self):
        if self.player is not None and self.player.poll() is None:
            self.player.terminate()
        self.player = None

    def play(self):
        if self.project is None:
            return
        try:
            player = ffplay()
            if not player:
                raise ValueError("Para reproducir el tramo con audio, incluye ffplay junto a FFmpeg.")
            step = self.current_step()
            start = parse_time(self.at.get())
            end = self.duration
            if step and step["start"] <= start < step["end"]:
                end = step["end"]
            if start >= end:
                raise ValueError("La marca de tiempo coincide con el fin del vídeo.")
            self.stop_player()
            self.player = subprocess.Popen([player, "-loglevel", "error", "-autoexit",
                                            "-ss", str(start), "-t", str(end - start),
                                            "-window_title", "Vídeo a Guía", str(self.project.video)])
        except (OSError, ValueError) as error:
            self.error(error)

    def manual_capture(self):
        index = self.selected_index()
        if not self.ready() or index is None:
            return
        try:
            at = parse_time(self.at.get())
            step = self.guide[index]
            if not step["start"] - 0.0005 <= at < step["end"]:
                raise ValueError("Elige una marca dentro del paso seleccionado.")
            at = max(step["start"], at)
        except ValueError as error:
            self.error(error)
            return
        project = self.project
        folder = project.path / "evidencia" / "manual"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{uuid4().hex}.jpg"

        def complete(result):
            image, actual = result
            if actual >= step["end"]:
                image.unlink(missing_ok=True)
                raise ValueError("No hay un fotograma en esa posición dentro del paso.")
            item = evidence(project, image, actual, actual, "Captura manual")
            step["evidence"].append(item)
            step["evidence"].sort(key=lambda entry: entry["start"])
            step["images"] = [item["image"]]
            self.save(index)
            self.status.set("Captura añadida y seleccionada para exportar.")

        self.run_job(lambda job: capture(project.video, self.info["video_index"], at, path, job),
                     complete, "Capturando fotograma…")

    def edit(self):
        index = self.selected_index()
        if not self.ready() or index is None:
            return
        step = self.guide[index]
        result = Form(self.root, "Editar paso", FIELDS, step).result
        if result is None:
            return
        if not result["title"]:
            self.error("El paso necesita un título.")
            return
        step.update(result)
        self.save(index)
        choices = [item for item in step["evidence"] if item.get("image")]
        if choices and messagebox.askyesno("Capturas", "¿Elegir las capturas para exportar?", parent=self.root):
            self.choose_images(index, choices)

    def choose_images(self, index, choices):
        window = tk.Toplevel(self.root)
        window.title("Capturas para exportar")
        window.geometry("450x480")
        window.transient(self.root)
        listing = tk.Listbox(window, selectmode="extended", exportselection=False)
        listing.pack(fill="both", expand=True, padx=10, pady=10)
        scrollbar = ttk.Scrollbar(listing, command=listing.yview)
        scrollbar.pack(side="right", fill="y")
        listing.configure(yscrollcommand=scrollbar.set)
        step = self.guide[index]
        for position, item in enumerate(choices):
            listing.insert("end", f"{timestamp(item['start'])} · {item['kind']}")
            if item["image"] in step["images"]:
                listing.selection_set(position)

        def finish():
            step["images"] = list(dict.fromkeys(choices[i]["image"] for i in listing.curselection()))
            self.save(index)
            window.destroy()

        self.button(window, "Guardar selección", finish, primary=True).pack(pady=(0, 10))
        window.grab_set()

    def split_step(self):
        index = self.selected_index()
        if not self.ready() or index is None:
            return
        step = self.guide[index]
        value = simpledialog.askstring("Dividir paso", "Marca de corte", parent=self.root,
                                       initialvalue=self.at.get())
        if value is None:
            return
        try:
            at = parse_time(value)
            if not step["start"] < at < step["end"]:
                raise ValueError("El corte debe quedar dentro del paso.")
        except ValueError as error:
            self.error(error)
            return
        self.guide[index:index + 1] = [slice_step(step, step["start"], at), slice_step(step, at, step["end"])]
        self.save(index)

    def merge(self):
        index = self.selected_index()
        if not self.ready() or index is None or index + 1 >= len(self.guide):
            return
        first, second = self.guide[index:index + 2]
        merged = {**first, "end": second["end"]}
        for key, _ in FIELDS:
            separator = " / " if key == "title" else "\n"
            merged[key] = separator.join(dict.fromkeys(filter(None, (first[key], second[key]))))
        merged["images"] = list(dict.fromkeys(first["images"] + second["images"]))
        merged["evidence"] = sorted(first["evidence"] + second["evidence"], key=lambda item: item["start"])
        merged["audio"] = " / ".join(dict.fromkeys((first.get("audio", ""), second.get("audio", ""))))
        self.guide[index:index + 2] = [merged]
        self.save(index)

    def document(self):
        if not self.ready():
            return
        metadata = self.project.get("document")
        if not metadata.get("software"):
            metadata["software"] = next((step["software"] for step in self.guide if step.get("software")), "")
        result = Form(self.root, "Datos del documento", DOCUMENT, metadata).result
        if result and result["title"]:
            self.project.set("document", result)
            self.status.set("Datos del documento guardados.")
        elif result:
            self.error("El documento necesita un título.")

    def export_dialog(self):
        if not self.ready() or not self.guide:
            self.error("Analiza un vídeo antes de exportar.")
            return
        window = tk.Toplevel(self.root)
        window.title("Exportar guía")
        window.transient(self.root)
        window.grab_set()
        content = ttk.Frame(window, padding=16)
        content.pack(fill="both")
        fields = {}
        for label, key in (("Word editable (.docx)", "word"), ("PDF", "pdf"),
                           ("Capturas", "images"), ("Marcas de tiempo", "times")):
            fields[key] = tk.BooleanVar(value=True)
            ttk.Checkbutton(content, text=label, variable=fields[key]).pack(anchor="w", pady=4)

        def begin():
            options = {key: value.get() for key, value in fields.items()}
            if not options["word"] and not options["pdf"]:
                self.error("Selecciona al menos Word o PDF.")
                return
            metadata = self.project.get("document")
            filename = re.sub(r'[<>:"/\\|?*]+', "_", metadata["title"]).strip(". ") or "Guía"
            target = filedialog.asksaveasfilename(title="Nombre base de los documentos", parent=window,
                                                  initialfile=filename)
            if not target:
                return
            base = Path(target)
            if base.suffix.lower() in (".pdf", ".docx"):
                base = base.with_suffix("")
            if any((base.parent / f"{base.name}.{suffix}").exists() for suffix, enabled in
                   (("docx", options["word"]), ("pdf", options["pdf"])) if enabled):
                if not messagebox.askyesno("Exportación", "¿Reemplazar los archivos de salida?",
                                           parent=window):
                    return
            window.destroy()
            options["language"] = self.project.get("guide_language", self.language.get())
            project, guide = self.project, self.guide
            def prepare(job):
                warnings = []
                paths, error = export(project, base, metadata, guide, options, job, warn=warnings.append)
                return paths, error, warnings

            self.run_job(prepare, self.exported, "Generando documentos…")

        self.button(content, "Elegir destino", begin, primary=True).pack(anchor="e", pady=(10, 0))

    def exported(self, result):
        paths, error, warnings = result
        files = "\n".join(str(path) for path in paths)
        if warnings:
            files += "\n\nCapturas omitidas · " + str(len(warnings)) + "\n"
            files += "\n".join(warnings[:3])
        if error:
            self.status.set("La conversión a PDF falló. El Word se conservó.")
            self.error(f"{self.status.get()}\n{files}\n\n{error}")
        else:
            self.status.set(f"Archivos exportados · {len(paths)}")
            show = messagebox.showwarning if warnings else messagebox.showinfo
            show("Exportación", files, parent=self.root)

    def close(self):
        if self.job:
            if not messagebox.askyesno("Salir", "¿Cancelar la operación en curso y cerrar la app?",
                                       parent=self.root):
                return
            self.cancel()
            self.root.after(125, self.exit_when_idle)
            return
        self.shutdown()

    def exit_when_idle(self):
        if self.job:
            self.root.after(125, self.exit_when_idle)
        else:
            self.shutdown()

    def shutdown(self):
        self.invalidate_preview()
        self.stop_player()
        self.root.destroy()


def main():
    root = Root()
    App(root)
    root.mainloop()
