# foobar2000-plex-rating-sync

Two-way sync between **foobar2000** star ratings (stored inside each music file as a tag) and **Plex** music ratings.

Plex never reads rating tags from your files and never writes them back. This script bridges the gap using the Plex API and [`mutagen`](https://mutagen.readthedocs.io/):

- Rate a track in foobar2000 -> the rating shows up in Plex.
- Rate a track in Plex or Plexamp -> the rating is written into the file's tag, so foobar2000 shows it too.

Because the rating lives in the file, it also survives retagging in foobar2000 (the built-in database rating does not).

## Requirements

- Python 3.8 or newer
- A Plex server with a music library
- This PC can read the music files (local drive or network share)
- Written and tested on Windows. The path handling is cross-platform but has not been tested elsewhere.

## Install

```
git clone <this repository>
cd foobar2000-plex-rating-sync
pip install -r requirements.txt
```

## Configure (required)

Copy `config.example.json` to `config.json` (or just run the script once and it creates `config.json` for you), then edit it. **The script will not run until you change every `CHANGE_ME` value.**

| Setting | What to put there |
| --- | --- |
| `plex_url` | Address of your Plex server, e.g. `http://192.168.1.50:32400` |
| `plex_token` | Your Plex token (see below). You can leave this empty and set the `PLEX_TOKEN` environment variable instead. |
| `library` | The exact name of your Plex music library, e.g. `Music` |
| `tag_name` | The tag that holds the rating. Default `STARS`. |
| `plex_path_prefix` | The start of the file paths **as Plex sees them** (see "Path mapping") |
| `local_path_prefix` | Where that same folder is **on the PC running this script** |

`config.json` is listed in `.gitignore`, so your settings and token are never committed. **Do not paste your token into any file that is committed to Git.**

Tip: use forward slashes in paths (`D:/Music`). If you use backslashes in JSON you must double each one (`D:\\Music`).

### Finding your Plex token

In Plex Web, open any item, click the **...** menu, choose **Get Info**, then **View XML**. The address bar of the page that opens ends with `X-Plex-Token=...`. Copy the value after the `=`. (Plex occasionally changes its menus. Search Plex Support for "Finding an authentication token / X-Plex-Token" if this doesn't match.)

The token belongs to one Plex user. Ratings in Plex are per user, so the script syncs the account that owns the token.

### Path mapping

Plex stores each track's file path as *Plex* sees it, which is often different from how the PC running this script sees the same file. You tell the script how to translate with two settings.

1. In Plex Web, open a track, **...** > **Get Info** > **View XML**, and find `file="..."`. That is the path as Plex sees it, for example:
   `\\NAS\Music\Some Artist\Some Album\01 - Song.flac`
2. Work out where the same file is on your PC, for example:
   `D:\Music\Some Artist\Some Album\01 - Song.flac`
3. Remove the part they have in common (`Some Artist\Some Album\01 - Song.flac`). What's left at the front of each path are the two settings:
   - `plex_path_prefix`: `//NAS/Music`
   - `local_path_prefix`: `D:/Music`

More examples:

| Plex sees | Your PC sees | `plex_path_prefix` | `local_path_prefix` |
| --- | --- | --- | --- |
| `\\NAS\Music\...` | `M:\...` (mapped drive) | `//NAS/Music` | `M:/` |
| `/mnt/music/...` (Plex on Linux) | `\\NAS\music\...` | `/mnt/music` | `//NAS/music` |
| `D:\Music\...` (Plex on this PC) | `D:\Music\...` | leave both empty | leave both empty |

If the paths don't line up, the summary at the end of every run will show tracks counted as `unmapped` or `missing`. Run with `--dry-run` first to check.

## foobar2000 setup

The script reads and writes a normal tag on the file (default name `STARS`, value 1 to 5, half stars allowed such as `3.5`). In foobar2000:

- Use a rating control that writes to a **file tag** with tag name `STARS` and max value `5`.
- Show it in a playlist column with the pattern `$meta(STARS)`.

The built-in rating from the *Playback Statistics* component is stored in foobar2000's database, not in the file, so it is not what this script syncs.

## Run it

First do a preview on a small slice, then everything, then the real thing:

```
python sync_plex_ratings.py --dry-run --only "Some Artist"
python sync_plex_ratings.py --dry-run
python sync_plex_ratings.py
```

A dry run prints `PUSH` (file -> Plex), `PULL` (Plex -> file) and `CONFLICT` lines and changes nothing.

| Option | Meaning |
| --- | --- |
| `--dry-run` | Show what would change, write nothing |
| `--only TEXT` | Only tracks whose file path contains `TEXT` |
| `--prefer newest\|file\|plex` | Who wins if both sides changed (default `newest`) |
| `--backup DIR` | Copy each file to `DIR` before its tag is rewritten |
| `--config FILE` | Use a config file other than `config.json` |
| `--force` | Ignore the cache and compare everything again |

**Close foobar2000 before running** so it isn't holding the files open. If foobar2000 still shows old stars afterwards, right-click the tracks and choose **Reload info**.

### How the sync decides

For each track the script compares the file's tag, the Plex rating, and the value both sides agreed on at the last run:

| What changed | Result |
| --- | --- |
| Only the file's tag | Pushed to Plex |
| Only the Plex rating | Written into the file's tag |
| Both, to different values | Conflict: `--prefer` decides (default: the newer change) |

Removing a rating on one side never removes it on the other side.

Plex stores ratings on a 0-10 scale, so tag values 1-5 become Plex 2-10 (`3.5` becomes 7).

After the first run only files whose modified time changed are re-read, so repeat runs are much faster. The first run on a large library can take a while.

Supported file types for writing: FLAC, OGG, Opus, MP3 (ID3 `TXXX` frame), M4A/MP4. Other types can be read but not written.

Every write is logged in `plex_sync_log.csv` (old and new value per file).

## Run it automatically (Windows)

Rather than slowing down foobar2000's startup, schedule the sync:

1. Open **Task Scheduler** > **Create Basic Task**.
2. Trigger: **When I log on** (or daily).
3. Action: **Start a program** > browse to `sync_only.bat` in this folder.

The sync should run while foobar2000 is closed.

## Safety

Pulling a rating from Plex rewrites part of the music file. Before the first real run, test on a small folder with `--only` and consider `--backup`. Back up your library if it matters to you.

## Troubleshooting

- **`unmapped` / `missing` counts are high**: fix the path mapping (see above).
- **Nothing changes in Plex**: you may have only done a dry run. Refresh Plex Web and look at the *track* ratings (album ratings are a separate field the script doesn't touch).
- **`PULL` errors**: the file may be read-only or open in another program.
- **`ModuleNotFoundError`**: run `pip install -r requirements.txt`.
