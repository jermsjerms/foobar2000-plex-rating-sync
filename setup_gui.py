"""
Setup & run GUI for the foobar2000 <-> Plex two-way rating sync.

Front-end only: all sync logic stays in sync_plex_ratings.py (or
sync_plex_ratings_2way.py). This window edits config.json next to the
script and launches it, streaming its output into the log pane.

Run it with:  python setup_gui.py   (or double-click "Setup GUI.bat")
"""
import json
import os
import queue
import subprocess
import sys
import threading

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
EXAMPLE_CONFIG = os.path.join(HERE, "config.example.json")

STARS_HELP = (
    "IMPORTANT - foobar2000 has TWO rating systems, and this sync only understands one of them:\n\n"
    "  * STARS tag (used by this sync): a custom tag named STARS holding a number of stars\n"
    "    from 0.5 to 5 in half steps (e.g. 4 or 4.5). Written as a user text frame in MP3,\n"
    "    a 'STARS' field in FLAC/OGG/Opus, and an iTunes free-form field in M4A.\n\n"
    "  * Built-in Rating (NOT read by this sync): foobar2000's own Rating menu / RATING field.\n"
    "    It is stored as a POPM frame in MP3 and a 'RATING' tag in FLAC/OGG, on a whole-star\n"
    "    1-5 scale. The sync ignores it completely.\n\n"
    "How to rate in foobar2000 so the sync picks it up:\n"
    "  1. Select track(s) -> Properties (Alt+Enter) -> add or edit a custom field named\n"
    "     STARS with a value like 4 or 4.5.\n"
    "  2. For speed, bind hotkeys or a Masstagger action that sets the STARS field.\n"
    "  3. If your library already uses the built-in Rating/POPM system, convert it to STARS\n"
    "     once (Masstagger or Mp3tag), then rate through STARS from then on.\n\n"
    "If your workflow uses a different tag name, change 'Rating tag name' below - it must\n"
    "match exactly what foobar2000 writes (e.g. STARS, RATING, MY-stars...)."
)


def find_script():
    """Locate the sync script next to this GUI.

    Returns (path, mode) where mode is one of:
      'flag' - script accepts a --config FILE argument
      'auto' - script auto-reads config.json from its own folder
      'none' - script keeps its settings hard-coded inside itself
    """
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
        self.geometry("860x760")
        self.minsize(720, 560)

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
        self._load_config()
        self.after(100, self._poll_queue)

        if script:
            status = f"Script: {os.path.basename(script)}"
            if config_mode == "none":
                status += "  (note: this script keeps its settings inside itself)"
        else:
            status = "No sync script found next to this GUI!"
        self.status_var.set(status)

    # ------------------------------------------------------------------ UI

    def _build(self):
        pad = dict(padx=8, pady=4)
        self.status_var = tk.StringVar(value="")

        root = ttk.Frame(self)
        root.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        # --- Plex server ---
        f_plex = ttk.LabelFrame(root, text="Plex server")
        f_plex.pack(fill=tk.X, **pad)
        ttk.Label(f_plex, text="Server URL:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_plex, textvariable=self.url_var, width=42).grid(row=0, column=1, sticky="we", padx=6, pady=3)
        ttk.Label(f_plex, text="Token:").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        self.token_entry = ttk.Entry(f_plex, textvariable=self.token_var, width=42, show="\u2022")
        self.token_entry.grid(row=1, column=1, sticky="we", padx=6, pady=3)
        ttk.Checkbutton(f_plex, text="show", variable=self.show_token_var,
                        command=self._toggle_token).grid(row=1, column=2, sticky="w")
        ttk.Label(f_plex, text="Library:").grid(row=2, column=0, sticky="w", padx=6, pady=3)
        self.library_combo = ttk.Combobox(f_plex, textvariable=self.library_var, width=44)
        self.library_combo.grid(row=2, column=1, sticky="we", padx=6, pady=3)
        ttk.Button(f_plex, text="Test connection", command=self._test_connection)\
            .grid(row=0, column=2, rowspan=3, sticky="ns", padx=6, pady=3)
        f_plex.columnconfigure(1, weight=1)
        hint = ttk.Label(f_plex, foreground="#666",
                         text="Token: in Plex Web open any item -> ... -> Get Info -> View XML -> copy the "
                              "X-Plex-Token= value from the URL.  'Test connection' fills the library list.")
        hint.grid(row=3, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))

        # --- Paths ---
        f_paths = ttk.LabelFrame(root, text="File paths (how Plex sees files vs. how this PC sees them)")
        f_paths.pack(fill=tk.X, **pad)
        ttk.Label(f_paths, text="Plex path prefix:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_paths, textvariable=self.plex_prefix_var).grid(row=0, column=1, sticky="we", padx=6, pady=3)
        ttk.Label(f_paths, text="Local path prefix:").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_paths, textvariable=self.local_prefix_var).grid(row=1, column=1, sticky="we", padx=6, pady=3)
        ttk.Button(f_paths, text="Browse...", command=self._browse_local)\
            .grid(row=1, column=2, sticky="w", padx=6, pady=3)
        f_paths.columnconfigure(1, weight=1)

        f_auto = ttk.LabelFrame(f_paths, text="Auto-detect (easiest): paste ONE full path of the same file from each side")
        f_auto.grid(row=2, column=0, columnspan=3, sticky="we", padx=6, pady=6)
        ttk.Label(f_auto, text="Path as Plex sees it:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_auto, textvariable=self.sample_plex_var).grid(row=0, column=1, sticky="we", padx=6, pady=3)
        ttk.Label(f_auto, text="Path on this PC:").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_auto, textvariable=self.sample_local_var).grid(row=1, column=1, sticky="we", padx=6, pady=3)
        ttk.Button(f_auto, text="Derive prefixes", command=self._derive)\
            .grid(row=2, column=1, sticky="w", padx=6, pady=(3, 6))
        f_auto.columnconfigure(1, weight=1)
        note = ttk.Label(f_paths, foreground="#666", wraplength=800, justify="left",
                         text="Leave both prefixes empty when Plex and this PC see the files at the exact same path. "
                              "See README 'Path mapping' for details.")
        note.grid(row=3, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 4))

        # --- Tag ---
        f_tag = ttk.LabelFrame(root, text="Rating tag")
        f_tag.pack(fill=tk.X, **pad)
        ttk.Label(f_tag, text="Rating tag name:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_tag, textvariable=self.tag_var, width=20).grid(row=0, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(f_tag, textvariable=tk.StringVar(value=""), foreground="#666",
                  text="Default STARS. Must match the tag foobar2000 writes.").grid(row=0, column=2, sticky="w", padx=6)
        tk.Message(f_tag, text=STARS_HELP, width=820, justify="left",
                   font=("Segoe UI", 9)).grid(row=1, column=0, columnspan=3, sticky="w", padx=6, pady=(0, 6))

        # --- Run ---
        f_run = ttk.LabelFrame(root, text="Run sync")
        f_run.pack(fill=tk.X, **pad)
        ttk.Label(f_run, text="Conflict winner:").grid(row=0, column=0, sticky="w", padx=6, pady=3)
        ttk.Combobox(f_run, textvariable=self.prefer_var, width=10, state="readonly",
                     values=("newest", "file", "plex")).grid(row=0, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(f_run, text="Only paths containing:").grid(row=0, column=2, sticky="w", padx=6, pady=3)
        ttk.Entry(f_run, textvariable=self.only_var, width=24).grid(row=0, column=3, sticky="we", padx=6, pady=3)
        ttk.Label(f_run, text="Backup folder (optional):").grid(row=1, column=0, sticky="w", padx=6, pady=3)
        ttk.Entry(f_run, textvariable=self.backup_var, width=30).grid(row=1, column=1, columnspan=2,
                                                                     sticky="we", padx=6, pady=3)
        ttk.Button(f_run, text="Browse...", command=self._browse_backup)\
            .grid(row=1, column=3, sticky="w", padx=6, pady=3)
        ttk.Checkbutton(f_run, text="Dry run (preview only, writes nothing)",
                        variable=self.dry_run_var).grid(row=2, column=0, columnspan=2, sticky="w", padx=6, pady=3)
        f_run.columnconfigure(3, weight=1)
        btns = ttk.Frame(f_run)
        btns.grid(row=3, column=0, columnspan=4, sticky="w", padx=6, pady=(3, 6))
        self.btn_dry = ttk.Button(btns, text="Dry run", command=lambda: self._run_sync(dry=True))
        self.btn_dry.pack(side="left", padx=(0, 6))
        self.btn_sync = ttk.Button(btns, text="Sync now", command=lambda: self._run_sync(dry=False))
        self.btn_sync.pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Save settings", command=self._save_config).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Open log file", command=self._open_log).pack(side="left")

        # --- Log ---
        f_log = ttk.LabelFrame(root, text="Output / log")
        f_log.pack(fill=tk.BOTH, expand=True, **pad)
        self.log_text = scrolledtext.ScrolledText(f_log, height=12, state="disabled",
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
            self.q.put(f"Failed to start the script: {e}")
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