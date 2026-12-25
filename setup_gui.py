"""
Setup & run GUI for the foobar2000 <-> Plex two-way rating sync.

Front-end only: all sync logic stays in sync_plex_ratings.py (or
sync_plex_ratings_2way.py). This window edits config.json next to the
script/exe and launches it, streaming its output into the log pane.

Run it with:  python setup_gui.py   (or double-click "Setup GUI.bat",
or the packaged setup_gui.exe - config.json is always created next to it).
"""
import json
import os
import queue
import subprocess
import sys
import threading

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

if getattr(sys, "frozen", False):
    # Packaged exe: keep config/cache/logs next to the executable, not in temp
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
EXAMPLE_CONFIG = os.path.join(HERE, "config.example.json")

STARS_HELP = (
    "foobar2000 has TWO rating systems - this sync only reads/writes the STARS tag:\n"
    "  * STARS tag (used here): custom tag 'STARS', value 0.5-5 stars in half steps (e.g. 4.5).\n"
    "    Stored as TXXX:STARS in MP3, a 'STARS' field in FLAC/OGG/Opus, an iTunes free-form\n"
    "    field in M4A.\n"
    "  * Built-in Rating / RATING field (IGNORED by this sync): POPM frame in MP3, 'RATING'\n"
    "    tag in FLAC/OGG, whole stars 1-5.\n"
    "To rate so the sync picks it up: select track(s) -> Properties (Alt+Enter) -> add/edit a\n"
    "custom field named STARS (e.g. 4.5); or use hotkeys/Masstagger to set STARS. Already using\n"
    "the built-in Rating? Convert it to STARS once (Masstagger/Mp3tag), then rate via STARS.\n"
    "Using a different tag name? Change 'Rating tag name' above to match exactly what\n"
    "foobar2000 writes."
)


class Tooltip:
    """Small hover tooltip that appears below a widget after a short delay."""

    def __init__(self, widget, text, delay=450):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after_id = None
        self._win = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._after_id = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._after_id is not None:
            self.widget.after_cancel(self._after_id)
            self._after_id = None

    def _show(self):
        if self._win is not None or not self.text:
            return
        x = self.widget.winfo_rootx() + 14
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self._win = tk.Toplevel(self.widget)
        self._win.wm_overrideredirect(True)
        try:
            self._win.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(self._win, text=self.text, justify="left",
                 background="#ffffe1", relief="solid", borderwidth=1,
                 font=("Segoe UI", 9), wraplength=380).pack(ipadx=7, ipady=5)
        self._win.geometry(f"+{x}+{y}")

    def _hide(self, _event=None):
        self._cancel()
        if self._win is not None:
            self._win.destroy()
            self._win = None


def find_script():
    """Locate the sync engine next to this GUI.

    Returns (path, mode) where mode is one of:
      'exe'  - packaged build: sync_plex_ratings.exe sits next to this exe
      'flag' - script accepts a --config FILE argument
      'auto' - script auto-reads config.json from its own folder
      'none' - script keeps its settings hard-coded inside itself
    """
    if getattr(sys, "frozen", False):
        exe = os.path.join(HERE, "sync_plex_ratings.exe")
        if os.path.exists(exe):
            return exe, "exe"
    candidates = ["sync_plex_ratings.py", "sync_plex_ratings_2way.py"]
    sources = []
    for name in candidates:
        path = os.path.join(HERE, name)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8", errors="ignore") as f:
                    sources.append((path, f.read()))
            except OSError:
                sources.append((path, ""))
    for path, src in sources:
        if "--config" in src:
            return path, "flag"
    for path, src in sources:
        if "config.json" in src:
            return path, "auto"
    for path, _src in sources:
        return path, "none"
    return None, "none"


def derive_prefixes(plex_path, local_path):
    """Compute (plex_path_prefix, local_path_prefix) from one matching pair of full paths.

    Uses the longest common directory *suffix*: the fronts of each path become the
    prefixes, which is exactly what the sync's path mapper expects.
    """
    def dirs(p):
        p = p.replace("/", "\\").strip().strip('"')
        comps = [c for c in p.split("\\") if c]
        return comps[:-1] if comps else []   # drop the file name

    pd, ld = dirs(plex_path), dirs(local_path)
    n = 0
    while (n < len(pd) and n < len(ld)
           and pd[len(pd) - 1 - n].lower() == ld[len(ld) - 1 - n].lower()):
        n += 1
    plex_prefix = "\\".join(pd[:len(pd) - n])
    local_prefix = "\\".join(ld[:len(ld) - n])
    # restore UNC leading slashes if needed
    if plex_path.replace("/", "\\").startswith("\\\\") and plex_prefix:
        plex_prefix = "\\\\" + plex_prefix
    if local_path.replace("/", "\\").startswith("\\\\") and local_prefix:
        local_prefix = "\\\\" + local_prefix
    return plex_prefix, local_prefix


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Foobar2000 <-> Plex Rating Sync - Setup")
        self.minsize(760, 600)

        self.q = queue.Queue()
        self.proc = None

        script, config_mode = find_script()
        self.script_path = script
        self.config_mode = config_mode

        self.url_var = tk.StringVar()
        self.token_var = tk.StringVar()
        self.library_var = tk.StringVar()
        self.tag_var = tk.StringVar(value="STARS")
        self.plex_prefix_var = tk.StringVar()
        self.local_prefix_var = tk.StringVar()
        self.sample_plex_var = tk.StringVar()
        self.sample_local_var = tk.StringVar()
        self.prefer_var = tk.StringVar(value="newest")
        self.only_var = tk.StringVar()
        self.backup_var = tk.StringVar()
        self.dry_run_var = tk.BooleanVar(value=False)
        self.show_token_var = tk.BooleanVar(value=False)

        self._build()
        self._fit_window()
        self._load_config()
        self.after(100, self._poll_queue)

        if script:
            status = f"Engine: {os.path.basename(script)}"
            if config_mode == "none":
                status += "  (note: this script keeps its settings inside itself)"
        else:
            status = "No sync script found next to this GUI!"
        self.status_var.set(status)

    # ------------------------------------------------------------------ UI

    def _tip(self, *widgets, text):
        """Attach a hover tooltip to one or more widgets."""
        for w in widgets:
            Tooltip(w, text)

    def _fit_window(self):
        """Size the window so every section is visible on first open."""
        self.update_idletasks()
        req_w = self.winfo_reqwidth()
        req_h = self.winfo_reqheight()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        w = min(max(req_w, 880), int(screen_w * 0.95))
        h = min(req_h, int(screen_h * 0.92))
        self.geometry(f"{w}x{h}")

    def _build(self):
        pad = dict(padx=8, pady=3)
        self.status_var = tk.StringVar(value="")

        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # --- Plex server ---
        f_plex = ttk.LabelFrame(root, text="Plex server")
        f_plex.pack(fill=tk.X, **pad)
        lbl = ttk.Label(f_plex, text="Server URL:")
        lbl.grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_plex, textvariable=self.url_var, width=42)
        ent.grid(row=0, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="Address of your Plex server including port, e.g. http://192.168.1.50:32400")
        lbl = ttk.Label(f_plex, text="Token:")
        lbl.grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.token_entry = ttk.Entry(f_plex, textvariable=self.token_var, width=42, show="\u2022")
        self.token_entry.grid(row=1, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, self.token_entry,
                  text="Your Plex authentication token (X-Plex-Token).\n"
                       "In Plex Web: open any item -> ... -> Get Info -> View XML, then copy the\n"
                       "value after X-Plex-Token= in the address bar.\n"
                       "Leave empty to use the PLEX_TOKEN environment variable instead.")
        ttk.Checkbutton(f_plex, text="show", variable=self.show_token_var,
                        command=self._toggle_token).grid(row=1, column=2, sticky="w")
        lbl = ttk.Label(f_plex, text="Library:")
        lbl.grid(row=2, column=0, sticky="w", padx=6, pady=3)
        self.library_combo = ttk.Combobox(f_plex, textvariable=self.library_var, width=44)
        self.library_combo.grid(row=2, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, self.library_combo,
                  text="Exact name of your Plex music library, e.g. 'Music'.\n"
                       "'Test connection' verifies your settings and fills this list automatically.")
        btn = ttk.Button(f_plex, text="Test connection", command=self._test_connection)
        btn.grid(row=0, column=2, rowspan=3, sticky="ns", padx=6, pady=3)
        self._tip(btn, text="Checks that the URL and token work, then loads your library list into the dropdown.")
        f_plex.columnconfigure(1, weight=1)
        hint = ttk.Label(f_plex, foreground="#666",
                         text="Hover any field for help. 'Test connection' fills the library list.")
        hint.grid(row=3, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 3))

        # --- Paths ---
        f_paths = ttk.LabelFrame(root, text="File paths (how Plex sees files vs. how this PC sees them)")
        f_paths.pack(fill=tk.X, **pad)
        lbl = ttk.Label(f_paths, text="Plex path prefix:")
        lbl.grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_paths, textvariable=self.plex_prefix_var)
        ent.grid(row=0, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="The start of file paths AS PLEX SEES THEM, e.g. //NAS/Music.\n"
                       "Leave empty when Plex and this PC see the files at the same path.")
        lbl = ttk.Label(f_paths, text="Local path prefix:")
        lbl.grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_paths, textvariable=self.local_prefix_var)
        ent.grid(row=1, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="Where that same folder lives ON THIS PC, e.g. D:/Music or a mapped drive like M:/.")
        btn = ttk.Button(f_paths, text="Browse...", command=self._browse_local)
        btn.grid(row=1, column=2, sticky="w", padx=6, pady=3)
        f_paths.columnconfigure(1, weight=1)

        f_auto = ttk.LabelFrame(f_paths, text="Auto-detect (easiest): paste ONE full path of the same file from each side")
        f_auto.grid(row=2, column=0, columnspan=3, sticky="we", padx=6, pady=5)
        lbl = ttk.Label(f_auto, text="Path as Plex sees it:")
        lbl.grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_auto, textvariable=self.sample_plex_var)
        ent.grid(row=0, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="Full 'file=' path of one track from Plex: Get Info -> View XML.\n"
                       "Example: \\\\NAS\\Music\\Artist\\Album\\01 - Song.flac")
        lbl = ttk.Label(f_auto, text="Path on this PC:")
        lbl.grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_auto, textvariable=self.sample_local_var)
        ent.grid(row=1, column=1, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="Where that SAME file is on this PC, e.g. D:\\Music\\Artist\\Album\\01 - Song.flac")
        btn = ttk.Button(f_auto, text="Derive prefixes", command=self._derive)
        btn.grid(row=2, column=1, sticky="w", padx=6, pady=(3, 5))
        self._tip(btn, text="Computes both path prefixes from the two sample paths above.")
        f_auto.columnconfigure(1, weight=1)
        note = ttk.Label(f_paths, foreground="#666", wraplength=800, justify="left",
                         text="Not sure? Use Auto-detect above - it works out both prefixes for you.")
        note.grid(row=3, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 3))

        # --- Tag ---
        f_tag = ttk.LabelFrame(root, text="Rating tag")
        f_tag.pack(fill=tk.X, **pad)
        lbl = ttk.Label(f_tag, text="Rating tag name:")
        lbl.grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_tag, textvariable=self.tag_var, width=20)
        ent.grid(row=0, column=1, sticky="w", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="The tag foobar2000 writes ratings to. Default 'STARS' with values\n"
                       "0.5-5 in half steps (e.g. 4.5). Must match exactly what foobar writes.")
        tk.Message(f_tag, text=STARS_HELP, width=800, justify="left",
                   font=("Segoe UI", 8)).grid(row=1, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))

        # --- Run ---
        f_run = ttk.LabelFrame(root, text="Run sync")
        f_run.pack(fill=tk.X, **pad)
        lbl = ttk.Label(f_run, text="Conflict winner:")
        lbl.grid(row=0, column=0, sticky="w", padx=6, pady=3)
        combo = ttk.Combobox(f_run, textvariable=self.prefer_var, width=10, state="readonly",
                             values=("newest", "file", "plex"))
        combo.grid(row=0, column=1, sticky="w", padx=6, pady=3)
        self._tip(lbl, combo,
                  text="If BOTH sides changed a rating since the last sync, who wins:\n"
                       "newest = whichever side changed most recently (default)\n"
                       "file    = always trust the foobar2000 file tag\n"
                       "plex    = always trust the Plex rating")
        lbl = ttk.Label(f_run, text="Only paths containing:")
        lbl.grid(row=0, column=2, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_run, textvariable=self.only_var, width=24)
        ent.grid(row=0, column=3, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="Optional filter: only process tracks whose path contains this text\n"
                       "(e.g. an artist or album name). Great for testing before a full run.")
        lbl = ttk.Label(f_run, text="Backup folder (optional):")
        lbl.grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ent = ttk.Entry(f_run, textvariable=self.backup_var, width=30)
        ent.grid(row=1, column=1, columnspan=2, sticky="we", padx=6, pady=3)
        self._tip(lbl, ent,
                  text="If set, each file is copied to this folder before its tag is rewritten.")
        btn = ttk.Button(f_run, text="Browse...", command=self._browse_backup)
        btn.grid(row=1, column=3, sticky="w", padx=6, pady=3)
        chk = ttk.Checkbutton(f_run, text="Dry run (preview only, writes nothing)",
                              variable=self.dry_run_var)
        chk.grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=3)
        self._tip(chk, text="Preview mode: shows every change that WOULD happen, but writes nothing.")
        f_run.columnconfigure(3, weight=1)
        btns = ttk.Frame(f_run)
        btns.grid(row=3, column=0, columnspan=4, sticky="w", padx=6, pady=(3, 5))
        self.btn_dry = ttk.Button(btns, text="Dry run", command=lambda: self._run_sync(dry=True))
        self.btn_dry.pack(side="left", padx=(0, 6))
        self._tip(self.btn_dry, text="Preview the sync without writing anything.")
        self.btn_sync = ttk.Button(btns, text="Sync now", command=lambda: self._run_sync(dry=False))
        self.btn_sync.pack(side="left", padx=(0, 6))
        self._tip(self.btn_sync, text="Save settings, then run the real two-way sync.")
        b = ttk.Button(btns, text="Save settings", command=self._save_config)
        b.pack(side="left", padx=(0, 6))
        self._tip(b, text="Write the form above to config.json (also done automatically before each run).")
        b = ttk.Button(btns, text="Open log file", command=self._open_log)
        b.pack(side="left")
        self._tip(b, text="Open the timestamped log - the full history of every run and change.")

        # --- Log ---
        f_log = ttk.LabelFrame(root, text="Output / log")
        f_log.pack(fill=tk.BOTH, expand=True, **pad)
        self.log_text = scrolledtext.ScrolledText(f_log, height=8, state="disabled",
                                                  font=("Consolas", 9), wrap="none")
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        ttk.Label(root, textvariable=self.status_var, foreground="#666")\
            .pack(fill=tk.X, side="bottom", padx=8, pady=(0, 4))

    def _toggle_token(self):
        self.token_entry.config(show="" if self.show_token_var.get() else "\u2022")

    # ------------------------------------------------------------- config

    def _load_config(self):
        data = {}
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError) as e:
                self._log(f"Warning: could not read {CONFIG_PATH}: {e}")
        elif os.path.exists(EXAMPLE_CONFIG):
            try:
                with open(EXAMPLE_CONFIG, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
        self.url_var.set(data.get("plex_url", ""))
        self.token_var.set(data.get("plex_token", ""))
        self.library_var.set(data.get("library", ""))
        self.tag_var.set(data.get("tag_name") or "STARS")
        self.plex_prefix_var.set(data.get("plex_path_prefix", ""))
        self.local_prefix_var.set(data.get("local_path_prefix", ""))

    def _save_config(self, quiet=False):
        data = {
            "plex_url": self.url_var.get().strip(),
            "plex_token": self.token_var.get().strip(),
            "library": self.library_var.get().strip(),
            "tag_name": self.tag_var.get().strip() or "STARS",
            "plex_path_prefix": self.plex_prefix_var.get().strip(),
            "local_path_prefix": self.local_prefix_var.get().strip(),
        }
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except OSError as e:
            messagebox.showerror("Save failed", f"Could not write config.json:\n{e}")
            return False
        if not quiet:
            self._log(f"Saved {CONFIG_PATH}")
        return True

    # ------------------------------------------------------------ actions

    def _browse_local(self):
        d = filedialog.askdirectory(title="Choose the folder that matches your Plex music path")
        if d:
            self.local_prefix_var.set(d.replace("/", "\\"))

    def _browse_backup(self):
        d = filedialog.askdirectory(title="Choose backup folder")
        if d:
            self.backup_var.set(d.replace("/", "\\"))

    def _derive(self):
        p = self.sample_plex_var.get().strip()
        l = self.sample_local_var.get().strip()
        if not p or not l:
            messagebox.showinfo("Auto-detect",
                                "Paste the full path of the SAME file from Plex (Get Info -> View XML -> file=...) "
                                "and from this PC, then click Derive prefixes.")
            return
        pp, lp = derive_prefixes(p, l)
        self.plex_prefix_var.set(pp)
        self.local_prefix_var.set(lp)
        self._log(f"Derived prefixes -> plex: '{pp}'  local: '{lp}'")

    def _test_connection(self):
        url = self.url_var.get().strip()
        token = self.token_var.get().strip()
        if not url or not token:
            messagebox.showinfo("Test connection", "Enter the Plex server URL and token first.")
            return
        threading.Thread(target=self._test_worker, args=(url, token), daemon=True).start()

    def _test_worker(self, url, token):
        try:
            from plexapi.server import PlexServer
            self.q.put(f"Connecting to {url} ...")
            plex = PlexServer(url, token, timeout=15)
            names = sorted(s.title for s in plex.library.sections())
            self.q.put(("LIBRARIES", names))
            self.q.put(f"Connection OK. Libraries found: {', '.join(names) if names else '(none)'}")
        except Exception as e:
            self.q.put(f"Connection FAILED: {type(e).__name__}: {e}")

    def _run_sync(self, dry):
        if not self.script_path:
            messagebox.showerror("No script", "No sync script found next to this GUI.")
            return
        if self.proc and self.proc.poll() is None:
            messagebox.showinfo("Already running", "A sync is already running - watch the log pane.")
            return
        if not self._save_config(quiet=True):
            return
        if self.config_mode == "exe":
            cmd = [self.script_path, "--no-pause"]
        else:
            cmd = [sys.executable, "-u", self.script_path]
            if self.config_mode == "flag":
                cmd += ["--config", CONFIG_PATH]
            try:
                with open(self.script_path, encoding="utf-8", errors="ignore") as f:
                    if "--no-pause" in f.read():
                        cmd.append("--no-pause")
            except OSError:
                pass
        if dry:
            cmd.append("--dry-run")
        prefer = self.prefer_var.get()
        if prefer and prefer != "newest":
            cmd += ["--prefer", prefer]
        only = self.only_var.get().strip()
        if only:
            cmd += ["--only", only]
        backup = self.backup_var.get().strip()
        if backup:
            cmd += ["--backup", backup]

        self._set_running(True)
        self._log(f"\n$ {' '.join(cmd)}\n")
        threading.Thread(target=self._spawn_worker, args=(cmd,), daemon=True).start()

    def _spawn_worker(self, cmd):
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as e:
            self.q.put(f"Failed to start the sync engine: {e}")
            self.q.put(("DONE", None))
            return
        for line in self.proc.stdout:
            self.q.put(line.rstrip("\n"))
        code = self.proc.wait()
        self.q.put(f"\n[finished with exit code {code}]")
        self.q.put(("DONE", code))

    def _set_running(self, running):
        state = "disabled" if running else "normal"
        self.btn_dry.config(state=state)
        self.btn_sync.config(state=state)

    def _open_log(self):
        log = os.path.join(HERE, "sync_plex_ratings.log")
        if not os.path.exists(log):
            log = os.path.join(HERE, "sync_plex_ratings_2way.log")
        if os.path.exists(log):
            try:
                os.startfile(log)  # noqa - Windows only
            except OSError as e:
                self._log(f"Could not open log: {e}")
        else:
            self._log("No log file yet - run a sync first.")

    # ---------------------------------------------------------- log pane

    def _log(self, text):
        self.q.put(text)

    def _poll_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple) and item[0] == "LIBRARIES":
                    self.library_combo["values"] = item[1]
                    continue
                if isinstance(item, tuple) and item[0] == "DONE":
                    self._set_running(False)
                    continue
                self.log_text.config(state="normal")
                self.log_text.insert(tk.END, str(item) + "\n")
                self.log_text.see(tk.END)
                self.log_text.config(state="disabled")
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)


def main():
    app = App()
    if "--selftest" in sys.argv:
        app.after(600, app.destroy)
    app.mainloop()
    if "--selftest" in sys.argv:
        print("SELFTEST OK")


if __name__ == "__main__":
    main()