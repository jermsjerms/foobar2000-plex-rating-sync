# Changelog

All notable changes to this project are documented here. Versions match the GitHub releases.

## [1.1.0] - Setup GUI, Tooltips & Pre-built Windows App
- New: setup/run GUI (`setup_gui.py` + `Setup GUI.bat`) - form-based config, Test connection with library dropdown, auto-detect path mapping, Dry run / Sync now with a live log pane, auto-sizing window, hover tooltips on every setting.
- New: pre-built Windows app releases (`setup_gui.exe` + `sync_plex_ratings.exe`), built by GitHub Actions on every tag; config/cache/logs are created next to the executables.
- New: built-in explanation of foobar2000's STARS tag vs. its built-in Rating/POPM system (GUI + README).
- Improved: `--no-pause` flag; config errors are printed and logged; README download/GUI/STARS sections.
- Fixed: packaged exe resolved `config.json` from the PyInstaller temp folder; it now uses the executable's folder.

## [1.0.0] - First stable release
- Two-way sync between foobar2000 rating tags and Plex ratings, decided per track against the last agreed value (cache).
- Conflict resolution via `--prefer newest|file|plex`; rating-removal propagation (`--keep-removals` to opt out).
- Half-star steps (Plex 0-10 mapped to 0-5 stars).
- Timestamped text log + machine-readable CSV of every change; any-key pause at the end of runs.
- CLI flags: `--dry-run`, `--only`, `--force`, `--backup`, `--config`.
