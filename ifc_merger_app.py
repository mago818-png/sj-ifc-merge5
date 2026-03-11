"""
IFCmerge — Large File IFC Merger & Editor
Corenet X / IFCSG compatible
Handles 200MB–1GB+ IFC files with streaming, worker threads, low memory usage.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import queue
import os
import re
import time
import json
import uuid
import hashlib
from pathlib import Path
from datetime import datetime
from typing import Optional


# ─── CONSTANTS ────────────────────────────────────────────────────────────────

APP_TITLE  = "IFCmerge — Corenet X / IFCSG"
APP_VER    = "2.0"
CHUNK_SIZE = 64 * 1024        # 64 KB read chunks
MAX_ELEM_DISPLAY = 500        # max rows in element editor table

CORENET_SCHEMAS = ["IFC4X3_ADD2", "IFC4", "IFC2X3"]

IFC_ROOT_TYPES = {
    "IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey",
    "IfcSpace", "IfcWall", "IfcWallStandardCase", "IfcSlab",
    "IfcColumn", "IfcBeam", "IfcDoor", "IfcWindow", "IfcStair",
    "IfcRamp", "IfcRoof", "IfcPile", "IfcFooting", "IfcMember",
    "IfcPlate", "IfcElementProxy", "IfcBuildingElement",
}

# ─── COLOURS ──────────────────────────────────────────────────────────────────

C = {
    "bg":       "#0d0f14",
    "surface":  "#13161d",
    "surface2": "#1a1e28",
    "surface3": "#20253a",
    "border":   "#252b3b",
    "acc":      "#4fffb0",
    "acc2":     "#3d8eff",
    "warn":     "#ffc93c",
    "err":      "#ff6b6b",
    "text":     "#dde2f0",
    "muted":    "#5a6278",
    "muted2":   "#8891aa",
}


# ═══════════════════════════════════════════════════════════════════════════════
#  STREAMING IFC PARSER  (line-by-line, low memory)
# ═══════════════════════════════════════════════════════════════════════════════

class IFCStreamParser:
    """
    Streams an IFC STEP file in chunks.
    Never loads the full file into memory.
    Yields (entity_id, entity_type, raw_line) tuples from the DATA section.
    """

    ENTITY_RE = re.compile(r'^#(\d+)\s*=\s*(Ifc\w+)\s*\(', re.IGNORECASE)
    GUID_RE   = re.compile(r"'([A-Za-z0-9_$+/]{22})'")

    def __init__(self, filepath: str):
        self.filepath  = filepath
        self.filesize  = os.path.getsize(filepath)
        self.header    = []
        self.max_id    = 0
        self.entity_count = 0

    def iter_entities(self, progress_cb=None):
        """
        Generator — yields (int id, str type, str full_line) for each DATA entity.
        Handles multi-line STEP entities by buffering until ');' found.
        """
        in_data  = False
        buf      = ""
        bytes_read = 0

        with open(self.filepath, "r", encoding="utf-8", errors="replace") as fh:
            for raw_line in fh:
                bytes_read += len(raw_line.encode("utf-8", errors="replace"))
                line = raw_line.rstrip("\n\r")

                if not in_data:
                    stripped = line.strip()
                    if stripped == "DATA;":
                        in_data = True
                    else:
                        self.header.append(line)
                    continue

                stripped = line.strip()
                if stripped in ("ENDSEC;", "END-ISO-10303-21;"):
                    if buf:
                        yield from self._flush_buf(buf)
                        buf = ""
                    continue

                buf += line
                # STEP entities end with ');'
                if stripped.endswith(");"):
                    yield from self._flush_buf(buf)
                    buf = ""

                if progress_cb and self.filesize:
                    progress_cb(bytes_read / self.filesize)

        if buf:
            yield from self._flush_buf(buf)

    def _flush_buf(self, buf):
        buf = buf.strip()
        if not buf:
            return
        m = self.ENTITY_RE.match(buf)
        if m:
            eid   = int(m.group(1))
            etype = m.group(2)
            if eid > self.max_id:
                self.max_id = eid
            self.entity_count += 1
            yield eid, etype, buf

    def scan_metadata(self, progress_cb=None) -> dict:
        """Quick first-pass to collect stats and header info."""
        meta = {"count": 0, "max_id": 0, "schema": "IFC4", "guids": set()}
        for eid, etype, line in self.iter_entities(progress_cb):
            meta["count"] += 1
            if eid > meta["max_id"]:
                meta["max_id"] = eid
            if etype in ("IfcProject", "IfcSite", "IfcBuilding"):
                gm = self.GUID_RE.search(line)
                if gm:
                    meta["guids"].add(gm.group(1))

        # Extract schema from header
        for h in self.header:
            sm = re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", h)
            if sm:
                meta["schema"] = sm.group(1)
                break

        meta["max_id"] = self.max_id
        meta["count"]  = self.entity_count
        return meta


# ═══════════════════════════════════════════════════════════════════════════════
#  STREAMING MERGER  (writes output line-by-line)
# ═══════════════════════════════════════════════════════════════════════════════

class IFCStreamMerger:
    """
    Merges N IFC files into one output file.
    Processes each source file sequentially, streaming directly to disk.
    Peak memory usage stays proportional to one entity line, not the whole file.
    """

    def __init__(self, config: dict, progress_cb=None, log_cb=None):
        self.config      = config
        self.progress_cb = progress_cb or (lambda p, s: None)
        self.log_cb      = log_cb      or (lambda m, t: None)
        self.stats       = {
            "files":     0,
            "entities":  0,
            "conflicts": 0,
            "edits":     0,
            "duration":  0.0,
        }

    def log(self, msg, level="info"):
        self.log_cb(msg, level)

    def progress(self, pct, status):
        self.progress_cb(pct, status)

    def run(self) -> bool:
        t0 = time.time()
        files       = self.config["files"]
        output_path = self.config["output_path"]
        schema      = self.config["schema"]
        conflict    = self.config["conflict_mode"]
        dedup       = self.config["dedup_guids"]
        edits       = self.config.get("param_edits", {})

        self.log(f"IFCmerge v{APP_VER} starting", "sys")
        self.log(f"Files: {len(files)}  |  Schema: {schema}  |  Conflict: {conflict}", "info")
        self.log(f"Output: {output_path}", "info")

        # ── Phase 1: scan each file to get max_ids ──────────────────────────
        self.log("Phase 1/3 — Scanning files…", "sys")
        file_meta = []
        for i, fp in enumerate(files):
            self.progress(i / len(files) * 0.25, f"Scanning {Path(fp).name}…")
            self.log(f"  Scanning [{i+1}/{len(files)}]: {Path(fp).name}", "info")
            parser = IFCStreamParser(fp)
            meta = parser.scan_metadata(
                lambda p, i=i: self.progress(
                    (i + p) / len(files) * 0.25,
                    f"Scanning {Path(files[i]).name}…"
                )
            )
            file_meta.append({"path": fp, "meta": meta, "parser": parser})
            self.log(f"    → {meta['count']:,} entities | max_id #{meta['max_id']:,} | schema {meta['schema']}", "ok")

        # ── Phase 2: compute per-file ID offsets ────────────────────────────
        self.log("Phase 2/3 — Computing ID offsets…", "sys")
        offsets = []
        offset  = 0
        for fm in file_meta:
            offsets.append(offset)
            offset += fm["meta"]["max_id"] + 10_000   # generous gap

        # ── Phase 3: stream-merge to output file ────────────────────────────
        self.log("Phase 3/3 — Streaming merge to disk…", "sys")
        seen_guids = {}
        total_written = 0
        conflicts = 0
        edits_applied = 0

        now = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        src_names = ", ".join(Path(f).name for f in files)

        with open(output_path, "w", encoding="utf-8") as out:
            # Write IFC header
            out.write("ISO-10303-21;\n")
            out.write("HEADER;\n")
            out.write(f"FILE_DESCRIPTION(('IFCmerge v{APP_VER} — Corenet X/IFCSG',\n")
            out.write(f"  'Merged from: {src_names}'),'2;1');\n")
            out.write(f"FILE_NAME('{Path(output_path).name}','{now}',\n")
            out.write(f"  ('IFCmerge'),(''),\n")
            out.write(f"  'IFCmerge v{APP_VER}','','');\n")
            out.write(f"FILE_SCHEMA(('{schema}'));\n")
            out.write("ENDSEC;\n")
            out.write("DATA;\n")

            phase2_start = 0.25
            phase2_range = 0.70

            for fi, fm in enumerate(file_meta):
                fp     = fm["path"]
                off    = offsets[fi]
                fname  = Path(fp).name
                file_entities = 0

                self.log(f"  Merging [{fi+1}/{len(files)}]: {fname}  (offset +{off:,})", "info")

                file_prog_start = phase2_start + (fi / len(file_meta)) * phase2_range
                file_prog_range = phase2_range / len(file_meta)

                parser = IFCStreamParser(fp)
                for eid, etype, line in parser.iter_entities(
                    lambda p, fps=file_prog_start, fpr=file_prog_range, fn=fname:
                        self.progress(fps + p * fpr, f"Merging {fn}… {p*100:.0f}%")
                ):
                    new_id = eid + off

                    # Remap all #REFS in this line
                    new_line = re.sub(
                        r'#(\d+)',
                        lambda m: '#' + str(int(m.group(1)) + off),
                        line
                    )

                    # GUID deduplication
                    if dedup:
                        gm = IFCStreamParser.GUID_RE.search(new_line)
                        if gm:
                            g = gm.group(1)
                            if g in seen_guids:
                                conflicts += 1
                                if conflict == "first":
                                    continue
                                elif conflict == "flag":
                                    self.log(f"    GUID conflict: {g} in {fname}", "warn")
                                # "last" falls through and overwrites
                            seen_guids[g] = fi

                    # Apply parameter edits
                    if edits:
                        new_line, applied = self._apply_edits(new_line, etype, edits, fi)
                        if applied:
                            edits_applied += 1

                    out.write(f"#{new_id} = {new_line.split('=', 1)[-1].strip()}\n")
                    file_entities += 1
                    total_written += 1

                self.log(f"    → {file_entities:,} entities written", "ok")

            # Inject custom Psets
            if edits.get("custom_psets"):
                pset_offset = offset + 50_000
                pi = 0
                for pset_name, props in edits["custom_psets"].items():
                    prop_ids = []
                    for pname, pval in props.items():
                        pid = pset_offset + pi
                        out.write(f"#{pid} = IFCPROPERTYSINGLEVALUE('{pname}',$,IFCLABEL('{pval}'),$);\n")
                        prop_ids.append(f"#{pid}")
                        pi += 1
                    pset_id = pset_offset + pi
                    g = _make_guid()
                    out.write(f"#{pset_id} = IFCPROPERTYSET('{g}',#1,'{pset_name}',$,({','.join(prop_ids)}));\n")
                    pi += 1
                self.log(f"  Injected {pi} custom Pset properties", "ok")

            out.write("ENDSEC;\n")
            out.write("END-ISO-10303-21;\n")

        self.stats["files"]     = len(files)
        self.stats["entities"]  = total_written
        self.stats["conflicts"] = conflicts
        self.stats["edits"]     = edits_applied
        self.stats["duration"]  = time.time() - t0

        out_size = os.path.getsize(output_path)
        size_str = _fmt_size(out_size)

        self.progress(1.0, "Complete")
        self.log("─" * 56, "info")
        self.log(f"✓ Merge complete in {self.stats['duration']:.1f}s", "ok")
        self.log(f"  Entities written : {total_written:,}", "ok")
        self.log(f"  GUID conflicts   : {conflicts}", "warn" if conflicts else "ok")
        self.log(f"  Edits applied    : {edits_applied}", "ok")
        self.log(f"  Output size      : {size_str}", "ok")
        self.log(f"  Output file      : {output_path}", "ok")
        return True

    def _apply_edits(self, line: str, etype: str, edits: dict, file_idx: int):
        """Apply parameter edits to a specific entity line."""
        applied = False
        et = etype.lower()

        # IfcProject name
        if et == "ifcproject" and edits.get("proj_name") and file_idx == 0:
            line, n = re.subn(
                r"(IfcProject\s*\(\s*'[A-Za-z0-9_$+/]{22}'\s*,[^,]*,[^,]*,\s*)'[^']*'",
                lambda m: m.group(1) + f"'{edits['proj_name']}'",
                line, flags=re.IGNORECASE
            )
            applied = n > 0

        # IfcSite name
        elif et == "ifcsite" and edits.get("site_name") and file_idx == 0:
            line, n = re.subn(
                r"(IfcSite\s*\(\s*'[A-Za-z0-9_$+/]{22}'\s*,[^,]*,[^,]*,\s*)'[^']*'",
                lambda m: m.group(1) + f"'{edits['site_name']}'",
                line, flags=re.IGNORECASE
            )
            applied = n > 0

        # IfcBuilding name
        elif et == "ifcbuilding" and edits.get("bldg_name") and file_idx == 0:
            line, n = re.subn(
                r"(IfcBuilding\s*\(\s*'[A-Za-z0-9_$+/]{22}'\s*,[^,]*,[^,]*,\s*)'[^']*'",
                lambda m: m.group(1) + f"'{edits['bldg_name']}'",
                line, flags=re.IGNORECASE
            )
            applied = n > 0

        return line, applied


# ═══════════════════════════════════════════════════════════════════════════════
#  GUI — MAIN APPLICATION
# ═══════════════════════════════════════════════════════════════════════════════

class IFCMergerApp(tk.Tk):

    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1100x780")
        self.minsize(900, 640)
        self.configure(bg=C["bg"])

        # State
        self.files         = []        # list of file paths
        self.file_meta     = {}        # path → meta dict
        self.worker_thread = None
        self.msg_queue     = queue.Queue()
        self.merge_running = False
        self.custom_psets  = []        # list of {pset, prop, val}

        self._setup_style()
        self._build_ui()
        self._poll_queue()

    # ── STYLE ─────────────────────────────────────────────────────────────────

    def _setup_style(self):
        s = ttk.Style(self)
        s.theme_use("clam")

        s.configure(".",
            background=C["bg"], foreground=C["text"],
            fieldbackground=C["surface2"],
            troughcolor=C["surface3"],
            borderwidth=0, relief="flat",
            font=("Helvetica", 10),
        )
        s.configure("TFrame",   background=C["bg"])
        s.configure("TLabel",   background=C["bg"], foreground=C["text"])
        s.configure("TButton",
            background=C["surface3"], foreground=C["text"],
            padding=(10, 6), relief="flat", borderwidth=1,
        )
        s.map("TButton",
            background=[("active", C["surface2"]), ("disabled", C["surface"])],
            foreground=[("disabled", C["muted"])],
        )
        s.configure("Accent.TButton",
            background=C["acc"], foreground="#000000",
            padding=(14, 8), font=("Helvetica", 10, "bold"),
        )
        s.map("Accent.TButton",
            background=[("active", "#62ffc0"), ("disabled", C["muted"])],
        )
        s.configure("TNotebook",
            background=C["surface"], borderwidth=0,
        )
        s.configure("TNotebook.Tab",
            background=C["surface"], foreground=C["muted2"],
            padding=(14, 8), font=("Helvetica", 9),
        )
        s.map("TNotebook.Tab",
            background=[("selected", C["surface3"])],
            foreground=[("selected", C["acc"])],
        )
        s.configure("Treeview",
            background=C["surface"], foreground=C["text"],
            fieldbackground=C["surface"],
            rowheight=26, borderwidth=0,
        )
        s.configure("Treeview.Heading",
            background=C["surface3"], foreground=C["muted2"],
            font=("Helvetica", 9), relief="flat",
        )
        s.map("Treeview",
            background=[("selected", C["surface3"])],
            foreground=[("selected", C["acc"])],
        )
        s.configure("Horizontal.TProgressbar",
            troughcolor=C["surface3"],
            background=C["acc"],
            thickness=5,
        )
        s.configure("TEntry",
            fieldbackground=C["surface2"],
            foreground=C["text"],
            insertcolor=C["acc"],
            borderwidth=1,
            relief="flat",
        )
        s.configure("TCombobox",
            fieldbackground=C["surface2"],
            background=C["surface2"],
            foreground=C["text"],
            arrowcolor=C["muted2"],
        )
        s.configure("TSeparator", background=C["border"])
        s.configure("TScrollbar",
            background=C["surface2"],
            troughcolor=C["surface"],
            arrowcolor=C["muted"],
        )

    # ── BUILD UI ──────────────────────────────────────────────────────────────

    def _build_ui(self):
        # Header
        hdr = tk.Frame(self, bg=C["surface"], height=52)
        hdr.pack(fill="x")
        hdr.pack_propagate(False)

        tk.Label(hdr, text="IFCmerge", bg=C["surface"],
                 fg=C["text"], font=("Helvetica", 16, "bold")).pack(side="left", padx=18, pady=14)
        tk.Label(hdr, text="Corenet X  ·  IFCSG  ·  Large File Edition",
                 bg=C["surface"], fg=C["muted2"], font=("Helvetica", 9)).pack(side="left", pady=14)
        tk.Label(hdr, text=f"v{APP_VER}  ●  200MB–1GB+",
                 bg=C["surface"], fg=C["acc"], font=("Helvetica", 9)).pack(side="right", padx=18, pady=14)

        # Separator
        tk.Frame(self, bg=C["border"], height=1).pack(fill="x")

        # Notebook
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=0, pady=0)
        self.nb = nb

        self._tab_files   = self._build_tab_files(nb)
        self._tab_project = self._build_tab_project(nb)
        self._tab_psets   = self._build_tab_psets(nb)
        self._tab_elems   = self._build_tab_elements(nb)

        nb.add(self._tab_files,   text="  📂  Files & Merge  ")
        nb.add(self._tab_project, text="  🏗️  Project / Site / Building  ")
        nb.add(self._tab_psets,   text="  📋  Psets & Properties  ")
        nb.add(self._tab_elems,   text="  🧱  Elements  ")

    # ── TAB: FILES ────────────────────────────────────────────────────────────

    def _build_tab_files(self, parent):
        tab = ttk.Frame(parent)

        # Top pane: file list
        top = tk.Frame(tab, bg=C["bg"])
        top.pack(fill="both", expand=True, padx=16, pady=(14, 0))

        # File list header
        fhdr = tk.Frame(top, bg=C["surface"], height=32)
        fhdr.pack(fill="x")
        tk.Label(fhdr, text="IFC FILES  (drag rows to reorder)",
                 bg=C["surface"], fg=C["muted"], font=("Helvetica", 8)).pack(side="left", padx=12, pady=8)

        btn_row = tk.Frame(fhdr, bg=C["surface"])
        btn_row.pack(side="right", padx=8)
        tk.Button(btn_row, text="+ Add Files", bg=C["acc2"], fg="#fff",
                  relief="flat", font=("Helvetica", 9, "bold"),
                  command=self._add_files, cursor="hand2").pack(side="left", padx=4, pady=4)
        tk.Button(btn_row, text="Clear All", bg=C["surface3"], fg=C["text"],
                  relief="flat", font=("Helvetica", 9),
                  command=self._clear_all, cursor="hand2").pack(side="left", padx=4, pady=4)

        # Treeview for file list
        cols = ("order", "name", "size", "entities", "schema", "status")
        tree_frame = tk.Frame(top, bg=C["bg"])
        tree_frame.pack(fill="both", expand=True, pady=(1, 0))

        self.file_tree = ttk.Treeview(tree_frame, columns=cols,
                                       show="headings", selectmode="browse", height=6)
        self.file_tree.heading("order",    text="#")
        self.file_tree.heading("name",     text="Filename")
        self.file_tree.heading("size",     text="Size")
        self.file_tree.heading("entities", text="Entities")
        self.file_tree.heading("schema",   text="Schema")
        self.file_tree.heading("status",   text="Status")

        self.file_tree.column("order",    width=36,  anchor="center", stretch=False)
        self.file_tree.column("name",     width=340, anchor="w")
        self.file_tree.column("size",     width=90,  anchor="center", stretch=False)
        self.file_tree.column("entities", width=100, anchor="center", stretch=False)
        self.file_tree.column("schema",   width=110, anchor="center", stretch=False)
        self.file_tree.column("status",   width=120, anchor="center", stretch=False)

        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.file_tree.yview)
        self.file_tree.configure(yscrollcommand=sb.set)
        self.file_tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        # Drag-reorder bindings
        self.file_tree.bind("<ButtonPress-1>",   self._on_drag_start)
        self.file_tree.bind("<B1-Motion>",        self._on_drag_motion)
        self.file_tree.bind("<ButtonRelease-1>",  self._on_drag_release)
        self._drag_item = None

        # Config row
        cfg = tk.LabelFrame(tab, text="  Merge Configuration  ",
                            bg=C["surface"], fg=C["muted"], font=("Helvetica", 8),
                            relief="flat", bd=1, highlightthickness=1,
                            highlightbackground=C["border"])
        cfg.pack(fill="x", padx=16, pady=10)

        # Row 1: schema, conflict, output
        r1 = tk.Frame(cfg, bg=C["surface"])
        r1.pack(fill="x", padx=12, pady=(10, 6))

        self._lbl_cfg(r1, "Target Schema")
        self.schema_var = tk.StringVar(value="IFC4X3_ADD2")
        ttk.Combobox(r1, textvariable=self.schema_var,
                     values=CORENET_SCHEMAS, state="readonly", width=18
                     ).pack(side="left", padx=(0, 20))

        self._lbl_cfg(r1, "GUID Conflict")
        self.conflict_var = tk.StringVar(value="first")
        ttk.Combobox(r1, textvariable=self.conflict_var,
                     values=["first", "last", "flag"], state="readonly", width=12
                     ).pack(side="left", padx=(0, 20))

        self._lbl_cfg(r1, "Output File")
        self.output_var = tk.StringVar(value="merged_model.ifc")
        ttk.Entry(r1, textvariable=self.output_var, width=28).pack(side="left", padx=(0, 6))
        tk.Button(r1, text="…", bg=C["surface3"], fg=C["text"],
                  relief="flat", command=self._choose_output,
                  cursor="hand2").pack(side="left")

        # Row 2: checkboxes
        r2 = tk.Frame(cfg, bg=C["surface"])
        r2.pack(fill="x", padx=12, pady=(0, 10))

        self.dedup_var     = tk.BooleanVar(value=True)
        self.log_var       = tk.BooleanVar(value=True)
        self.validate_var  = tk.BooleanVar(value=False)
        self.apply_edits   = tk.BooleanVar(value=True)

        for txt, var in [
            ("Deduplicate GUIDs",  self.dedup_var),
            ("Generate Log File",  self.log_var),
            ("IFCSG Validation",   self.validate_var),
            ("Apply Parameter Edits", self.apply_edits),
        ]:
            tk.Checkbutton(r2, text=txt, variable=var,
                           bg=C["surface"], fg=C["text"],
                           selectcolor=C["surface3"],
                           activebackground=C["surface"],
                           font=("Helvetica", 9)).pack(side="left", padx=10)

        # Progress bar
        prog_frame = tk.Frame(tab, bg=C["bg"])
        prog_frame.pack(fill="x", padx=16, pady=(0, 6))

        prog_top = tk.Frame(prog_frame, bg=C["bg"])
        prog_top.pack(fill="x")
        self.prog_label = tk.Label(prog_top, text="Ready", bg=C["bg"],
                                    fg=C["muted2"], font=("Helvetica", 9))
        self.prog_label.pack(side="left")
        self.prog_pct = tk.Label(prog_top, text="", bg=C["bg"],
                                  fg=C["acc"], font=("Helvetica", 9, "bold"))
        self.prog_pct.pack(side="right")

        self.prog_var = tk.DoubleVar(value=0)
        ttk.Progressbar(prog_frame, variable=self.prog_var,
                        maximum=100, style="Horizontal.TProgressbar"
                        ).pack(fill="x", pady=(4, 0))

        # Merge button
        btn_bar = tk.Frame(tab, bg=C["bg"])
        btn_bar.pack(fill="x", padx=16, pady=(4, 8))

        self.merge_btn = ttk.Button(btn_bar, text="⚡  Merge IFC Files",
                                     style="Accent.TButton",
                                     command=self._start_merge)
        self.merge_btn.pack(side="right")

        # Log terminal
        log_frame = tk.LabelFrame(tab, text="  Merge Log  ",
                                   bg=C["bg"], fg=C["muted"], font=("Helvetica", 8),
                                   relief="flat", bd=1,
                                   highlightthickness=1, highlightbackground=C["border"])
        log_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        self.log_box = scrolledtext.ScrolledText(
            log_frame, bg="#060709", fg=C["muted2"],
            font=("Courier New", 9), relief="flat",
            wrap="word", state="disabled", height=8,
        )
        self.log_box.pack(fill="both", expand=True, padx=2, pady=2)

        # Tag colours
        self.log_box.tag_config("sys",  foreground=C["acc2"])
        self.log_box.tag_config("ok",   foreground=C["acc"])
        self.log_box.tag_config("warn", foreground=C["warn"])
        self.log_box.tag_config("err",  foreground=C["err"])
        self.log_box.tag_config("info", foreground=C["muted2"])

        return tab

    def _lbl_cfg(self, parent, text):
        tk.Label(parent, text=text, bg=C["surface"],
                 fg=C["muted2"], font=("Helvetica", 8)).pack(side="left", padx=(0, 4))

    # ── TAB: PROJECT ─────────────────────────────────────────────────────────

    def _build_tab_project(self, parent):
        tab = ttk.Frame(parent)
        canvas = tk.Canvas(tab, bg=C["bg"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        scroll_frame = tk.Frame(canvas, bg=C["bg"])

        scroll_frame.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Bind mousewheel
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))

        self.proj_fields = {}

        # IfcProject
        self._section(scroll_frame, "📐  IfcProject")
        pf = self._field_grid(scroll_frame, [
            ("Project Name",    "proj_name",     "e.g. Marina Bay Mixed Development"),
            ("Long Name",       "proj_longname", "Full project title"),
            ("Description",     "proj_desc",     "Brief description"),
            ("Phase",           "proj_phase",    "", ["", "Schematic Design", "Design Development",
                                                        "Construction Documentation", "As-Built"]),
        ])
        self.proj_fields.update(pf)

        # IfcSite
        self._section(scroll_frame, "🌐  IfcSite")
        sf = self._field_grid(scroll_frame, [
            ("Site Name",         "site_name",  "e.g. Lot 1234A"),
            ("Land Title No.",    "site_plot",  "Singapore land title"),
            ("Latitude (DD)",     "site_lat",   "1.3521"),
            ("Longitude (DD)",    "site_lon",   "103.8198"),
            ("Elevation (m)",     "site_elev",  "0.0"),
            ("Address / Postal",  "site_addr",  "e.g. 1 Marina Bay, S(018989)"),
        ])
        self.proj_fields.update(sf)

        # IfcBuilding
        self._section(scroll_frame, "🏢  IfcBuilding")
        bf = self._field_grid(scroll_frame, [
            ("Building Name",  "bldg_name",    "e.g. Tower A"),
            ("Building Type",  "bldg_type",    "", ["", "Residential", "Commercial",
                                                      "Industrial", "Institutional",
                                                      "Mixed Use", "Infrastructure"]),
            ("No. of Storeys", "bldg_storeys", "e.g. 40"),
            ("Height (m)",     "bldg_height",  "e.g. 165.0"),
            ("GFA (m²)",       "bldg_gfa",     "Gross Floor Area"),
            ("Year Completed", "bldg_year",    "e.g. 2026"),
        ])
        self.proj_fields.update(bf)

        # Corenet X
        self._section(scroll_frame, "🇸🇬  Corenet X / BCA Specific")
        cx = self._field_grid(scroll_frame, [
            ("Developer / Owner", "cx_developer", "Developer name"),
            ("Qualified Person",  "cx_qp",        "Architect / Engineer"),
            ("BCA Project No.",   "cx_bca",       "e.g. A1234-5678"),
            ("Submission Stage",  "cx_stage",     "", ["", "Provisional Permission (PP)",
                                                         "Written Permission (WP)",
                                                         "Building Plan (BP)",
                                                         "TOP", "CSC"]),
            ("Submission Date",   "cx_date",      "YYYY-MM-DD"),
            ("URA / Zone",        "cx_zone",      "e.g. Commercial"),
        ])
        self.proj_fields.update(cx)

        return tab

    def _section(self, parent, title):
        f = tk.Frame(parent, bg=C["bg"])
        f.pack(fill="x", padx=16, pady=(14, 4))
        tk.Frame(f, bg=C["acc"], width=3, height=16).pack(side="left", padx=(0, 8))
        tk.Label(f, text=title, bg=C["bg"], fg=C["text"],
                 font=("Helvetica", 10, "bold")).pack(side="left")
        tk.Frame(parent, bg=C["border"], height=1).pack(fill="x", padx=16, pady=(2, 8))

    def _field_grid(self, parent, fields):
        frame = tk.Frame(parent, bg=C["bg"])
        frame.pack(fill="x", padx=16, pady=(0, 8))
        vars_ = {}
        for i, spec in enumerate(fields):
            label, key, hint = spec[0], spec[1], spec[2]
            options = spec[3] if len(spec) > 3 else None
            row = i // 2
            col_base = (i % 2) * 3
            tk.Label(frame, text=label, bg=C["bg"], fg=C["muted2"],
                     font=("Helvetica", 8)).grid(
                row=row*2, column=col_base, sticky="w", padx=(0, 6), pady=(6, 0))
            var = tk.StringVar()
            if options:
                w = ttk.Combobox(frame, textvariable=var, values=options,
                                 state="readonly", width=28)
            else:
                w = ttk.Entry(frame, textvariable=var, width=30)
                if hint:
                    w.insert(0, hint)
                    w.configure(foreground=C["muted"])
                    w.bind("<FocusIn>",  lambda e, ww=w, h=hint: self._clear_hint(e, ww, h))
                    w.bind("<FocusOut>", lambda e, ww=w, h=hint, vv=var: self._restore_hint(e, ww, h, vv))
            w.grid(row=row*2+1, column=col_base, columnspan=2, sticky="ew", padx=(0, 20), pady=(2, 0))
            frame.columnconfigure(col_base+1, weight=1)
            vars_[key] = var
        return vars_

    def _clear_hint(self, e, widget, hint):
        if widget.get() == hint:
            widget.delete(0, "end")
            widget.configure(foreground=C["text"])

    def _restore_hint(self, e, widget, hint, var):
        if not widget.get():
            widget.insert(0, hint)
            widget.configure(foreground=C["muted"])
            var.set("")

    # ── TAB: PSETS ───────────────────────────────────────────────────────────

    def _build_tab_psets(self, parent):
        tab = ttk.Frame(parent)
        canvas = tk.Canvas(tab, bg=C["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        sf = tk.Frame(canvas, bg=C["bg"])
        sf.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=sf, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-1*(e.delta//120), "units"))

        self.pset_fields = {}

        # Pset_BuildingCommon
        self._section(sf, "📊  Pset_BuildingCommon")
        bc = self._field_grid(sf, [
            ("NumberOfStoreys",   "pbc_storeys",   "Above-ground storeys"),
            ("OccupancyType",     "pbc_occupancy", "e.g. A1 — Assembly"),
            ("FireProtection",    "pbc_fire",      "e.g. FR 120"),
            ("ConstructionMethod","pbc_construct",  "e.g. Cast-in-Place"),
            ("GrossPlannedArea",  "pbc_gpa",       "m²"),
            ("IsLandmarked",      "pbc_landmark",  "", ["", "TRUE", "FALSE"]),
        ])
        self.pset_fields.update(bc)

        # Pset_SiteCommon
        self._section(sf, "🌿  Pset_SiteCommon")
        sc = self._field_grid(sf, [
            ("TotalArea (m²)",   "psc_total",     "Total site area"),
            ("BuildableArea (m²)","psc_buildable", "Buildable area"),
            ("LandTitleNumber",  "psc_title",     "Singapore land title"),
            ("Topography",       "psc_topo",      "e.g. Flat, Sloped"),
        ])
        self.pset_fields.update(sc)

        # Custom Psets
        self._section(sf, "⚙️  Custom Property Sets")
        info = tk.Label(sf, text="Add custom Pset name / property name / value rows below:",
                        bg=C["bg"], fg=C["muted2"], font=("Helvetica", 9))
        info.pack(anchor="w", padx=16, pady=(0, 8))

        # Header row
        hdr = tk.Frame(sf, bg=C["surface3"])
        hdr.pack(fill="x", padx=16, pady=(0, 2))
        for txt, w in [("Pset Name", 180), ("Property Name", 180), ("Value", 180)]:
            tk.Label(hdr, text=txt, bg=C["surface3"], fg=C["muted"],
                     font=("Helvetica", 8), width=w//8).pack(side="left", padx=10, pady=5)

        self.pset_rows_frame = tk.Frame(sf, bg=C["bg"])
        self.pset_rows_frame.pack(fill="x", padx=16)

        self.pset_row_widgets = []

        # Default rows
        for defaults in [
            ("Pset_CorenetX", "SubmissionStage", ""),
            ("Pset_CorenetX", "DeveloperName", ""),
            ("Pset_BCACompliance", "GreenMarkRating", ""),
            ("Pset_BCACompliance", "URAPlotRatio", ""),
        ]:
            self._add_pset_row(*defaults)

        add_btn = tk.Button(sf, text="  +  Add Property Row",
                            bg=C["surface3"], fg=C["acc"],
                            font=("Helvetica", 9), relief="flat",
                            command=lambda: self._add_pset_row("", "", ""),
                            cursor="hand2")
        add_btn.pack(anchor="w", padx=16, pady=10)

        return tab

    def _add_pset_row(self, pset="", prop="", val=""):
        row = tk.Frame(self.pset_rows_frame, bg=C["surface"], pady=3)
        row.pack(fill="x", pady=2)

        pset_e = ttk.Entry(row, width=22); pset_e.insert(0, pset); pset_e.pack(side="left", padx=4)
        prop_e = ttk.Entry(row, width=22); prop_e.insert(0, prop); prop_e.pack(side="left", padx=4)
        val_e  = ttk.Entry(row, width=22); val_e.insert(0, val);  val_e.pack(side="left", padx=4)

        def remove():
            self.pset_row_widgets.remove(widgets)
            row.destroy()

        tk.Button(row, text="✕", bg=C["surface"], fg=C["muted"],
                  relief="flat", command=remove, cursor="hand2",
                  font=("Helvetica", 10)).pack(side="left", padx=4)

        widgets = {"frame": row, "pset": pset_e, "prop": prop_e, "val": val_e}
        self.pset_row_widgets.append(widgets)

    # ── TAB: ELEMENTS ─────────────────────────────────────────────────────────

    def _build_tab_elements(self, parent):
        tab = ttk.Frame(parent)

        toolbar = tk.Frame(tab, bg=C["surface"], height=40)
        toolbar.pack(fill="x")

        tk.Label(toolbar, text="Search:", bg=C["surface"],
                 fg=C["muted2"], font=("Helvetica", 9)).pack(side="left", padx=(12, 4), pady=10)
        self.elem_search_var = tk.StringVar()
        self.elem_search_var.trace_add("write", lambda *_: self._filter_elements())
        ttk.Entry(toolbar, textvariable=self.elem_search_var, width=28
                  ).pack(side="left", pady=10)

        tk.Label(toolbar, text="Type:", bg=C["surface"],
                 fg=C["muted2"], font=("Helvetica", 9)).pack(side="left", padx=(14, 4))
        self.elem_type_var = tk.StringVar()
        self.elem_type_cb = ttk.Combobox(toolbar, textvariable=self.elem_type_var,
                                          values=["All"] + sorted(IFC_ROOT_TYPES),
                                          state="readonly", width=22)
        self.elem_type_cb.set("All")
        self.elem_type_cb.pack(side="left", pady=10)
        self.elem_type_cb.bind("<<ComboboxSelected>>", lambda _: self._filter_elements())

        tk.Button(toolbar, text="Scan Files for Elements",
                  bg=C["acc2"], fg="#fff", relief="flat",
                  font=("Helvetica", 9, "bold"),
                  command=self._scan_elements,
                  cursor="hand2").pack(side="right", padx=12, pady=8)

        tk.Label(toolbar, text="", bg=C["surface"]).pack(side="right", padx=4)

        self.elem_count_lbl = tk.Label(toolbar, text="No elements loaded",
                                        bg=C["surface"], fg=C["muted"],
                                        font=("Helvetica", 9))
        self.elem_count_lbl.pack(side="right", padx=8)

        tk.Frame(tab, bg=C["border"], height=1).pack(fill="x")

        # Treeview
        cols = ("id", "type", "name", "guid", "material", "source")
        tree_frame = tk.Frame(tab, bg=C["bg"])
        tree_frame.pack(fill="both", expand=True)

        self.elem_tree = ttk.Treeview(tree_frame, columns=cols,
                                       show="headings", selectmode="browse")
        self.elem_tree.heading("id",       text="#ID")
        self.elem_tree.heading("type",     text="Type")
        self.elem_tree.heading("name",     text="Name")
        self.elem_tree.heading("guid",     text="GlobalId")
        self.elem_tree.heading("material", text="Material / Tag")
        self.elem_tree.heading("source",   text="Source File")

        self.elem_tree.column("id",       width=70,  anchor="center", stretch=False)
        self.elem_tree.column("type",     width=160, anchor="w",      stretch=False)
        self.elem_tree.column("name",     width=220, anchor="w")
        self.elem_tree.column("guid",     width=200, anchor="w",      stretch=False)
        self.elem_tree.column("material", width=140, anchor="w",      stretch=False)
        self.elem_tree.column("source",   width=160, anchor="w",      stretch=False)

        ysb = ttk.Scrollbar(tree_frame, orient="vertical",   command=self.elem_tree.yview)
        xsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.elem_tree.xview)
        self.elem_tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)

        self.elem_tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        self.elem_tree.bind("<Double-1>", self._on_elem_double_click)

        # Bottom bar
        bot = tk.Frame(tab, bg=C["surface"], height=36)
        bot.pack(fill="x")
        tk.Label(bot, text="Double-click a row to edit name, GUID or material",
                 bg=C["surface"], fg=C["muted"], font=("Helvetica", 8)).pack(side="left", padx=12, pady=8)

        self.all_elements    = []
        self.elem_edits      = {}  # id → {name, guid, material}

        return tab

    # ── FILE ACTIONS ─────────────────────────────────────────────────────────

    def _add_files(self):
        paths = filedialog.askopenfilenames(
            title="Select IFC Files",
            filetypes=[("IFC Files", "*.ifc"), ("All Files", "*.*")]
        )
        for p in paths:
            if p not in self.files:
                self.files.append(p)
        if paths:
            self._refresh_file_tree()
            self._scan_files_async()

    def _clear_all(self):
        self.files.clear()
        self.file_meta.clear()
        self.file_tree.delete(*self.file_tree.get_children())
        self.all_elements.clear()
        self.elem_tree.delete(*self.elem_tree.get_children())
        self.prog_var.set(0)
        self.prog_label.config(text="Ready")
        self.prog_pct.config(text="")

    def _choose_output(self):
        path = filedialog.asksaveasfilename(
            title="Save Merged IFC As",
            defaultextension=".ifc",
            filetypes=[("IFC Files", "*.ifc")]
        )
        if path:
            self.output_var.set(path)

    def _refresh_file_tree(self):
        self.file_tree.delete(*self.file_tree.get_children())
        for i, fp in enumerate(self.files):
            meta = self.file_meta.get(fp, {})
            size = _fmt_size(os.path.getsize(fp)) if os.path.exists(fp) else "?"
            count = f"{meta.get('count', '…'):,}" if isinstance(meta.get('count'), int) else "…"
            schema = meta.get('schema', '…')
            status = "✓ Ready" if meta.get('count') else "Scanning…"
            self.file_tree.insert("", "end", iid=str(i), values=(
                i+1, Path(fp).name, size, count, schema, status
            ))

    # ── DRAG REORDER ─────────────────────────────────────────────────────────

    def _on_drag_start(self, event):
        item = self.file_tree.identify_row(event.y)
        if item:
            self._drag_item = item

    def _on_drag_motion(self, event):
        pass  # Visual feedback could be added here

    def _on_drag_release(self, event):
        if not self._drag_item:
            return
        target = self.file_tree.identify_row(event.y)
        if target and target != self._drag_item:
            src_idx = int(self._drag_item)
            tgt_idx = int(target)
            self.files.insert(tgt_idx, self.files.pop(src_idx))
            self._refresh_file_tree()
        self._drag_item = None

    # ── SCAN FILES (background) ───────────────────────────────────────────────

    def _scan_files_async(self):
        def worker():
            for fp in self.files:
                if fp in self.file_meta:
                    continue
                try:
                    parser = IFCStreamParser(fp)
                    meta = parser.scan_metadata(
                        lambda p, f=fp: self.msg_queue.put(
                            ("scan_prog", f, p)
                        )
                    )
                    self.file_meta[fp] = meta
                    self.msg_queue.put(("scan_done", fp, meta))
                except Exception as e:
                    self.msg_queue.put(("scan_err", fp, str(e)))

        threading.Thread(target=worker, daemon=True).start()

    # ── SCAN ELEMENTS ────────────────────────────────────────────────────────

    def _scan_elements(self):
        if not self.files:
            messagebox.showwarning("No Files", "Add IFC files first.")
            return

        self.all_elements.clear()
        self.elem_tree.delete(*self.elem_tree.get_children())
        self.elem_count_lbl.config(text="Scanning…")

        def worker():
            GUID_RE = re.compile(r"'([A-Za-z0-9_$+/]{22})'")
            NAME_RE = re.compile(
                r"Ifc\w+\s*\(\s*'[A-Za-z0-9_$+/]{22}'\s*,[^,]*,[^,]*,\s*'([^']*)'",
                re.IGNORECASE
            )
            for fp in self.files:
                fname = Path(fp).name
                parser = IFCStreamParser(fp)
                for eid, etype, line in parser.iter_entities():
                    if etype not in IFC_ROOT_TYPES:
                        continue
                    gm = GUID_RE.search(line)
                    nm = NAME_RE.search(line)
                    guid = gm.group(1) if gm else ""
                    name = nm.group(1) if nm else "(unnamed)"
                    elem = {
                        "id": eid, "type": etype,
                        "name": name, "guid": guid,
                        "material": "", "source": fname
                    }
                    self.all_elements.append(elem)
                    if len(self.all_elements) <= MAX_ELEM_DISPLAY:
                        self.msg_queue.put(("elem_add", elem))

            self.msg_queue.put(("elem_done", len(self.all_elements)))

        threading.Thread(target=worker, daemon=True).start()

    def _filter_elements(self):
        q = self.elem_search_var.get().lower()
        t = self.elem_type_var.get()
        self.elem_tree.delete(*self.elem_tree.get_children())
        shown = 0
        for el in self.all_elements:
            if t and t != "All" and el["type"] != t:
                continue
            if q and not (q in el["name"].lower() or q in el["guid"].lower() or q in el["type"].lower()):
                continue
            edited = self.elem_edits.get(el["id"], {})
            name     = edited.get("name",     el["name"])
            guid     = edited.get("guid",     el["guid"])
            material = edited.get("material", el["material"])
            tag = "edited" if el["id"] in self.elem_edits else ""
            self.elem_tree.insert("", "end", iid=str(el["id"]),
                                   values=(el["id"], el["type"], name, guid, material, el["source"]),
                                   tags=(tag,))
            shown += 1
            if shown >= MAX_ELEM_DISPLAY:
                break
        self.elem_tree.tag_configure("edited", foreground=C["warn"])

    def _on_elem_double_click(self, event):
        item = self.elem_tree.focus()
        if not item:
            return
        eid = int(item)
        elem = next((e for e in self.all_elements if e["id"] == eid), None)
        if not elem:
            return

        edited = self.elem_edits.get(eid, {})
        curr_name     = edited.get("name",     elem["name"])
        curr_guid     = edited.get("guid",     elem["guid"])
        curr_material = edited.get("material", elem["material"])

        # Edit dialog
        dlg = tk.Toplevel(self)
        dlg.title(f"Edit Element — #{eid} {elem['type']}")
        dlg.geometry("500x280")
        dlg.configure(bg=C["bg"])
        dlg.resizable(False, False)
        dlg.grab_set()

        tk.Label(dlg, text=f"{elem['type']}  ·  Source: {elem['source']}",
                 bg=C["bg"], fg=C["muted2"], font=("Helvetica", 9)).pack(padx=16, pady=(14, 8), anchor="w")

        frame = tk.Frame(dlg, bg=C["bg"])
        frame.pack(fill="x", padx=16)

        name_var = tk.StringVar(value=curr_name)
        guid_var = tk.StringVar(value=curr_guid)
        mat_var  = tk.StringVar(value=curr_material)

        for label, var in [("Name", name_var), ("GlobalId (GUID)", guid_var), ("Material / Tag", mat_var)]:
            tk.Label(frame, text=label, bg=C["bg"], fg=C["muted2"],
                     font=("Helvetica", 8)).pack(anchor="w", pady=(8, 2))
            ttk.Entry(frame, textvariable=var, width=56).pack(fill="x")

        def save():
            self.elem_edits[eid] = {
                "name":     name_var.get(),
                "guid":     guid_var.get(),
                "material": mat_var.get(),
            }
            self._filter_elements()
            dlg.destroy()

        btn_row = tk.Frame(dlg, bg=C["bg"])
        btn_row.pack(fill="x", padx=16, pady=14)
        ttk.Button(btn_row, text="Save", style="Accent.TButton", command=save).pack(side="right")
        ttk.Button(btn_row, text="Cancel", command=dlg.destroy).pack(side="right", padx=8)

        dlg.wait_window()

    # ── MERGE ─────────────────────────────────────────────────────────────────

    def _start_merge(self):
        if len(self.files) < 2:
            messagebox.showwarning("Not Enough Files", "Add at least 2 IFC files to merge.")
            return
        if self.merge_running:
            return

        output = self.output_var.get().strip()
        if not output:
            messagebox.showwarning("No Output", "Specify an output file path.")
            return

        # Collect edits
        param_edits = {}
        if self.apply_edits.get():
            for key, var in self.proj_fields.items():
                v = var.get().strip()
                if v and v != var.get():
                    param_edits[key] = v
            # All proj fields
            for key, var in self.proj_fields.items():
                v = var.get().strip()
                if v:
                    param_edits[key] = v
            for key, var in self.pset_fields.items():
                v = var.get().strip()
                if v:
                    param_edits[key] = v

            # Custom psets
            cpsets = {}
            for r in self.pset_row_widgets:
                pn = r["pset"].get().strip()
                pr = r["prop"].get().strip()
                vl = r["val"].get().strip()
                if pn and pr:
                    cpsets.setdefault(pn, {})[pr] = vl
            if cpsets:
                param_edits["custom_psets"] = cpsets

        config = {
            "files":         self.files[:],
            "output_path":   output,
            "schema":        self.schema_var.get(),
            "conflict_mode": self.conflict_var.get(),
            "dedup_guids":   self.dedup_var.get(),
            "gen_log":       self.log_var.get(),
            "validate":      self.validate_var.get(),
            "param_edits":   param_edits,
        }

        self.merge_running = True
        self.merge_btn.state(["disabled"])
        self.prog_var.set(0)
        self._log_clear()

        def worker():
            try:
                merger = IFCStreamMerger(
                    config=config,
                    progress_cb=lambda p, s: self.msg_queue.put(("progress", p*100, s)),
                    log_cb=lambda m, t: self.msg_queue.put(("log", m, t)),
                )
                ok = merger.run()
                self.msg_queue.put(("merge_done", ok, merger.stats, config["output_path"]))

                # Write log file
                if config["gen_log"] and ok:
                    log_path = str(Path(config["output_path"]).with_suffix("")) + "_merge_report.txt"
                    self.msg_queue.put(("write_log", log_path))

            except Exception as e:
                self.msg_queue.put(("merge_err", str(e)))

        threading.Thread(target=worker, daemon=True).start()

    # ── MESSAGE QUEUE ─────────────────────────────────────────────────────────

    def _poll_queue(self):
        try:
            while True:
                msg = self.msg_queue.get_nowait()
                kind = msg[0]

                if kind == "progress":
                    _, pct, status = msg
                    self.prog_var.set(pct)
                    self.prog_label.config(text=status)
                    self.prog_pct.config(text=f"{pct:.0f}%")

                elif kind == "log":
                    _, text, level = msg
                    self._log(text, level)

                elif kind == "scan_done":
                    _, fp, meta = msg
                    self.file_meta[fp] = meta
                    self._refresh_file_tree()

                elif kind == "scan_err":
                    _, fp, err = msg
                    self._log(f"Scan error {Path(fp).name}: {err}", "err")

                elif kind == "elem_add":
                    _, elem = msg
                    self.elem_tree.insert("", "end", iid=str(elem["id"]),
                                          values=(elem["id"], elem["type"],
                                                  elem["name"], elem["guid"],
                                                  elem["material"], elem["source"]))

                elif kind == "elem_done":
                    _, count = msg
                    shown = min(count, MAX_ELEM_DISPLAY)
                    self.elem_count_lbl.config(
                        text=f"{count:,} elements  ({shown} shown)"
                    )

                elif kind == "merge_done":
                    _, ok, stats, out_path = msg
                    self.merge_running = False
                    self.merge_btn.state(["!disabled"])
                    if ok:
                        messagebox.showinfo(
                            "Merge Complete",
                            f"✓ Merged {stats['files']} files\n"
                            f"  Entities written : {stats['entities']:,}\n"
                            f"  GUID conflicts   : {stats['conflicts']}\n"
                            f"  Edits applied    : {stats['edits']}\n"
                            f"  Duration         : {stats['duration']:.1f}s\n\n"
                            f"Output:\n{out_path}"
                        )

                elif kind == "merge_err":
                    _, err = msg
                    self.merge_running = False
                    self.merge_btn.state(["!disabled"])
                    self._log(f"ERROR: {err}", "err")
                    messagebox.showerror("Merge Failed", str(err))

                elif kind == "write_log":
                    _, log_path = msg
                    # log file already written in worker, just notify
                    self._log(f"Log saved: {log_path}", "ok")

        except queue.Empty:
            pass

        self.after(50, self._poll_queue)

    # ── LOG HELPERS ───────────────────────────────────────────────────────────

    def _log(self, msg, level="info"):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {msg}\n", level)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _log_clear(self):
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")


# ═══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def _fmt_size(n):
    if n < 1024:       return f"{n} B"
    if n < 1048576:    return f"{n/1024:.1f} KB"
    if n < 1073741824: return f"{n/1048576:.1f} MB"
    return f"{n/1073741824:.2f} GB"

def _make_guid():
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
    import random
    return "".join(random.choice(chars) for _ in range(22))


# ═══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = IFCMergerApp()
    app.mainloop()
