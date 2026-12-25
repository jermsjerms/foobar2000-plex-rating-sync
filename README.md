# foobar2000 ⇄ Plex Rating Sync

![Made with Claude](https://img.shields.io/badge/Made%20with-Claude-D97757?style=flat-square&logo=claude&logoColor=white)
![Python 3](https://img.shields.io/badge/Python-3-3776AB?style=flat-square&logo=python&logoColor=white)
![Platform: Windows](https://img.shields.io/badge/Platform-Windows-0078D4?style=flat-square&logo=windows&logoColor=white)
![Plex](https://img.shields.io/badge/Plex-API-E5A00D?style=flat-square&logo=plex&logoColor=white)
![Sync: two-way](https://img.shields.io/badge/Sync-two--way-2ea44f?style=flat-square)

<!--
Optional live badges. These only display once the repository is PUBLIC.
Check that jermsjerms/foobar2000-plex-rating-sync matches your GitHub username/repository name, then delete the
first and last lines of this block (the comment markers) to turn them on:

[![Latest release](https://img.shields.io/github/v/release/jermsjerms/foobar2000-plex-rating-sync?style=flat-square)](../../releases)
[![Downloads](https://img.shields.io/github/downloads/jermsjerms/foobar2000-plex-rating-sync/total?style=flat-square)](../../releases)
-->

Two-way sync between **foobar2000** rating tags and **Plex** music ratings. Rate a song in either
place and the next sync copies that change to the other side. Works with MP3 (ID3), M4A/MP4,
FLAC, OGG and Opus files.

## Download (pre-built Windows app)

Every [release](../../releases) includes a zip with two ready-to-run Windows executables — no
Python installation needed:

- `setup_gui.exe` — the setup/run window (double-click it)
- `sync_plex_ratings.exe` — the sync engine (the GUI finds it automatically; you can also
  double-click it on its own for a console sync)

Put both files in the same folder (any folder — e.g. your music folder). On first run the GUI
creates `config.json` **next to the executables**, along with the cache and the logs.
Prefer the command line or running from source? See Quick start below.

## Features

- **Two-way sync** — file tag → Plex and Plex → file tag, decided per track.
- **Only changes are touched** — a cache of the last agreed values means unchanged tracks are skipped.
- **Conflicts handled** — if both sides changed, `--prefer newest|file|plex` decides the winner (default: newest).
- **Removals propagate** — clearing a rating on one side clears it on the other (`--keep-removals` restores the old "removals stay local" behaviour).
- **Half-star steps** — Plex's 0–10 scale maps to 0–5 stars in 0.5 steps.
- **Full logging** — every run appends a timestamped entry per action to `sync_plex_ratings.log`, plus a machine-readable `plex_sync_log.csv`.
- **Dry run** — preview everything with `--dry-run` before writing anything.
- **Optional backups** — `--backup DIR` copies a file before its tag is rewritten.

## Quick start

```powershell
pip install -r requirements.txt
copy config.example.json config.json   # then edit config.json
python sync_plex_ratings.py --dry-run # preview
python sync_plex_ratings.py            # for real
```

Or just double-click `sync_only.bat`. The window stays open until you press any key, and the same
output is saved to `sync_plex_ratings.log` next to the script.

> Close foobar2000 first so it isn't holding the files open while their tags are rewritten.

## GUI setup (recommended for first-time users)

Instead of editing `config.json` by hand, run the setup window:

```powershell
python setup_gui.py
```

(or double-click `Setup GUI.bat` — or just run the packaged `setup_gui.exe` from a release zip)
It lets you:

- enter the Plex URL, token and library — with a **Test connection** button that verifies your
  settings and fills the library dropdown from your server,
- **auto-detect the path prefixes**: paste one full path of the same file from Plex (Get Info →
  View XML → `file=...`) and from your PC, and it computes both prefixes for you,
- pick the rating tag name, with a built-in explanation of foobar2000's STARS tag vs. its
  built-in Rating/POPM system (see below),
- run **Dry run** and **Sync now** with the output streaming live into a log pane.

It writes the same `config.json` described below, so the GUI and the CLI stay fully
interchangeable — everything can also be done from the command line at any time.

## Configuration (`config.json`)

The script will not run until every `CHANGE_ME` value is set. `config.json` is gitignored, so your
settings and token are never committed.

| Setting | What to put there |
| --- | --- |
| `plex_url` | Address of your Plex server, e.g. `http://192.168.1.50:32400` |
| `plex_token` | Your Plex token (see below). Can be left empty and set via the `PLEX_TOKEN` environment variable instead. |
| `library` | The exact name of your Plex music library, e.g. `Music` |
| `tag_name` | The tag that holds the rating. Default `STARS`. |
| `plex_path_prefix` | The start of the file paths **as Plex sees them** (see "Path mapping") |
| `local_path_prefix` | Where that same folder is **on the PC running this script** |

Tip: use forward slashes in paths (`D:/Music`). If you use backslashes in JSON you must double each one (`D:\\Music`).

### Finding your Plex token

In Plex Web, open any item, click the **...** menu, choose **Get Info**, then **View XML**. The
address bar of the page that opens ends with `X-Plex-Token=...`. Copy the value after the `=`.
(Plex occasionally changes its menus. Search Plex Support for "Finding an authentication token /
X-Plex-Token" if this doesn't match.)

The token belongs to one Plex user. Ratings in Plex are per user, so the script syncs the account
that owns the token.

### Path mapping

Plex stores each track's file path as *Plex* sees it, which is often different from how the PC
running this script sees the same file. You tell the script how to translate with two settings.

1. In Plex Web, open a track, **...** > **Get Info** > **View XML**, and find `file="..."`. That
   is the path as Plex sees it, for example:
   `\\NAS\Music\Some Artist\Some Album\01 - Song.flac`
2. Work out where the same file is on your PC, for example:
   `D:\Music\Some Artist\Some Album\01 - Song.flac`
3. Remove the part they have in common (`Some Artist\Some Album\01 - Song.flac`). What's left at
   the front of each path are the two settings:
   - `plex_path_prefix`: `//NAS/Music`
   - `local_path_prefix`: `D:/Music`

More examples:

| Plex sees | Your PC sees | `plex_path_prefix` | `local_path_prefix` |
| --- | --- | --- | --- |
| `\\NAS\Music\...` | `M:\...` (mapped drive) | `//NAS/Music` | `M:/` |
| `/mnt/music/...` (Plex on Linux) | `\\NAS\music\...` | `/mnt/music` | `//NAS/music` |
| `D:\Music\...` (Plex on this PC) | `D:\Music\...` | leave both empty | leave both empty |

If the paths don't line up, the summary at the end of every run will show tracks counted as
`unmapped` or `missing`. Run with `--dry-run` first to check.

## foobar2000: use the STARS tag, not the built-in Rating

foobar2000 has two rating systems and they are stored differently. This sync reads and writes
only the first one:

| System | Where it is stored | Scale | Read by this sync? |
| --- | --- | --- | --- |
| **STARS** custom tag | `TXXX:STARS` (MP3), `STARS` field (FLAC/OGG/Opus), iTunes free-form field (M4A) | 0.5–5 stars, halves OK | **Yes** |
| Built-in **Rating** / `RATING` field | `POPM` frame (MP3), `RATING` tag (FLAC/OGG) | whole stars 1–5 | No |

To rate in foobar2000 in a way the sync picks up:

1. Select track(s) → **Properties** (Alt+Enter) → add or edit a custom field named `STARS`
   with a value like `4` or `4.5`.
2. For speed, bind hotkeys or a Masstagger action that sets the `STARS` field.
3. Already using the built-in Rating/POPM system? Convert it to `STARS` once (Masstagger or
   Mp3tag), then rate through `STARS` from then on.

If your workflow uses a different tag name, set `tag_name` in `config.json` to match exactly what
foobar2000 writes.

## Usage

```
python sync_plex_ratings.py [options]

  --config FILE               use a config file other than ./config.json
  --dry-run                   show what would change, write nothing
  --prefer newest|file|plex   who wins when BOTH sides changed (default: newest)
  --backup DIR                copy a file to DIR before its tag is rewritten
  --only TEXT                 only process tracks whose file path contains TEXT
  --force                     ignore the cache and re-compare everything
  --keep-removals             don't propagate rating removals between the two sides
  --no-pause                  don't wait for a keypress before closing (used by the GUI)
```

### How it decides (per track)

Using the value both sides agreed on at the last run:

| Situation | Result |
| --- | --- |
| Only the file's tag changed | pushed to Plex (`PUSH`) |
| Only the Plex rating changed | written into the file's tag (`PULL`) |
| Rating cleared on one side | cleared on the other side too (`REMOVE IN PLEX` / `REMOVE IN FILE`) |
| Both changed and differ | conflict, resolved by `--prefer` |
| Neither changed | skipped (fast path via cache) |

## Files it writes (all next to the script, all gitignored)

| File | Purpose |
| --- | --- |
| `sync_plex_ratings.log` | Timestamped human-readable log of every run and action |
| `plex_sync_log.csv` | Machine-readable row per actual change (time, direction, path, old, new) |
| `plex_rating_cache.json` | Last agreed rating + file mtime per track, so only changes are processed |

## Notes and limitations

- Ratings sync in 0.5-star steps; values are rounded to the nearest half star.
- Removing a rating is only propagated if the track had a known rating at the last sync.
- Tested with foobar2000's `STARS` tag; other tag names work via `tag_name` in the config.
- Close foobar2000 during a run; rewriting tags while it holds files open can fail (errors are logged and retried next run).

## License

MIT — see [LICENSE](LICENSE).