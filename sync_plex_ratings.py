"""
Two-way sync between foobar2000 STARS file tags and Plex user ratings.

Quick start (full instructions are in README.md):
  1. Copy config.example.json to config.json and fill in your own settings.
  2. python sync_plex_ratings.py --dry-run --only "Some Artist"
  3. python sync_plex_ratings.py

Options:
  --config FILE               use a config file other than ./config.json
  --dry-run                   show what would change, write nothing
  --prefer newest|file|plex   who wins when BOTH sides changed (default newest)
  --backup DIR                copy a file to DIR before its tag is rewritten
  --only TEXT                 only process tracks whose file path contains TEXT
  --force                     ignore the cache and re-compare everything
  --keep-removals             old behaviour: a rating removed on one side
                              is never propagated to the other

How it decides (per track), using the value both sides agreed on at the last run:
  only the file's tag changed -> pushed to Plex
  only the Plex rating changed -> written into the file's tag
  both changed and differ      -> conflict, resolved by --prefer
Removing a rating on one side clears it on the other side too (use
--keep-removals for the old behaviour where removals are left alone).
Every run is also appended, with timestamps, to sync_plex_ratings.log next
to this script, so results survive even if the console window closes.
Close foobar2000 first so it isn't holding files open.
"""
import argparse
import csv
import datetime
import json
import os
import shutil
import sys

from mutagen import File
from mutagen.id3 import ID3, ID3NoHeaderError, TXXX
from mutagen.mp4 import MP4, MP4FreeForm
from plexapi.server import PlexServer

if getattr(sys, "frozen", False):
    # Packaged exe: keep config/cache/logs next to the executable, not in temp
    HERE = os.path.dirname(sys.executable)
else:
    HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "config.json")
EXAMPLE_CONFIG = os.path.join(HERE, "config.example.json")
CACHE_FILE = os.path.join(HERE, "plex_rating_cache.json")
LOG_FILE = os.path.join(HERE, "plex_sync_log.csv")
LOG_TXT = os.path.join(HERE, "sync_plex_ratings.log")


def log_line(msg):
    """Print to console and append a timestamped entry to the text log."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {msg}"
    print(line)
    try:
        with open(LOG_TXT, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass  # logging must never break the sync itself


# ---------------------------------------------------------------- config

def load_config(path):
    if not os.path.exists(path):
        if path == DEFAULT_CONFIG and os.path.exists(EXAMPLE_CONFIG):
            shutil.copy(EXAMPLE_CONFIG, path)
            sys.exit(f"Created {path}\nOpen it, fill in your settings, then run this again.")
        sys.exit(f"Config file not found: {path}")
    with open(path, encoding="utf-8") as f:
        try:
            cfg = json.load(f)
        except json.JSONDecodeError as e:
            sys.exit(f"{path} is not valid JSON: {e}\n"
                     "Tip: use forward slashes in paths (D:/Music), or double every backslash.")
    # The token can come from the PLEX_TOKEN environment variable instead of the file.
    cfg["plex_token"] = os.environ.get("PLEX_TOKEN") or cfg.get("plex_token", "")
    cfg.setdefault("tag_name", "STARS")
    cfg.setdefault("plex_path_prefix", "")
    cfg.setdefault("local_path_prefix", "")
    for key in ("plex_url", "plex_token", "library", "tag_name"):
        value = str(cfg.get(key, "")).strip()
        if not value or "CHANGE_ME" in value:
            sys.exit(f"Please set \"{key}\" in {path}")
    for key in ("plex_path_prefix", "local_path_prefix"):
        if "CHANGE_ME" in str(cfg[key]):
            sys.exit(f"Please set \"{key}\" in {path} (see README, \"Path mapping\")")
    return cfg


def make_path_mapper(plex_prefix, local_prefix):
    """Return a function that turns a path as Plex sees it into a path on this PC."""
    pp = plex_prefix.replace("\\", "/").rstrip("/")
    lp = local_prefix.rstrip("\\/")

    def to_local(plex_path):
        if not pp:   # Plex and this PC see the files at the same path
            return os.path.normpath(plex_path)
        p = plex_path.replace("\\", "/")
        if p.lower() == pp.lower() or p.lower().startswith(pp.lower() + "/"):
            return os.path.normpath(lp + p[len(pp):])
        return None

    return to_local


# ------------------------------------------------------------ tag handling

def plex_stars(rating):
    """Plex 0-10 scale -> stars in 0.5 steps, or None if unrated."""
    if rating is None or rating <= 0:
        return None
    return round(rating) / 2


def read_stars(path, tag):
    """The rating tag as a float (0.5-5 in half steps), or None if missing."""
    tag = tag.upper()
    try:
        audio = File(path)
    except Exception:
        return None
    if audio is None or audio.tags is None:
        return None
    tags, raw = audio.tags, None
    try:
        if hasattr(tags, "getall"):  # MP3 / ID3
            for frame in tags.getall("TXXX"):
                if frame.desc.upper() == tag and frame.text:
                    raw = str(frame.text[0])
                    break
        else:
            for key in tags.keys():
                if key.upper().endswith(tag):  # FLAC/OGG 'STARS', M4A '----:...:STARS'
                    val = tags[key]
                    val = val[0] if isinstance(val, list) else val
                    raw = val.decode("utf-8", "ignore") if isinstance(val, bytes) else str(val)
                    break
    except Exception:
        return None
    if raw is None:
        return None
    try:
        stars = float(raw.strip().replace(",", "."))
    except ValueError:
        return None
    if stars <= 0:
        return None
    return round(min(stars, 5.0) * 2) / 2


def write_stars(path, stars, tag):
    """Write the rating tag in the same style foobar2000 uses. Raises on failure."""
    tag = tag.upper()
    val = f"{stars:g}"
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        for frame in list(tags.getall("TXXX")):
            if frame.desc.upper() == tag:
                tags.delall(f"TXXX:{frame.desc}")
        tags.add(TXXX(encoding=3, desc=tag, text=[val]))
        tags.save(path, v2_version=3 if tags.version[1] == 3 else 4)
    elif ext in (".m4a", ".mp4"):
        audio = MP4(path)
        if audio.tags is None:
            audio.add_tags()
        for key in [k for k in audio.tags.keys() if k.upper().endswith(":" + tag)]:
            del audio.tags[key]
        audio.tags["----:com.apple.iTunes:" + tag] = [MP4FreeForm(val.encode("utf-8"))]
        audio.save()
    elif ext in (".flac", ".ogg", ".opus"):
        audio = File(path)
        if audio is None:
            raise ValueError("could not open file")
        if audio.tags is None:
            audio.add_tags()
        audio[tag] = [val]
        audio.save()
    else:
        raise ValueError(f"unsupported format {ext}")


def remove_stars(path, tag):
    """Delete the rating tag entirely (used when a rating was cleared)."""
    tag = tag.upper()
    ext = os.path.splitext(path)[1].lower()
    if ext == ".mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            return
        for frame in list(tags.getall("TXXX")):
            if frame.desc.upper() == tag:
                tags.delall(f"TXXX:{frame.desc}")
        tags.save(path, v2_version=3 if tags.version[1] == 3 else 4)
    elif ext in (".m4a", ".mp4"):
        audio = MP4(path)
        if audio is None or audio.tags is None:
            return
        for key in [k for k in audio.tags.keys() if k.upper().endswith(":" + tag)]:
            del audio.tags[key]
        audio.save()
    elif ext in (".flac", ".ogg", ".opus"):
        audio = File(path)
        if audio is None or audio.tags is None:
            return
        for key in [k for k in list(audio.tags.keys()) if k.upper().endswith(tag)]:
            del audio.tags[key]
        audio.save()
    else:
        raise ValueError(f"unsupported format {ext}")


def resolve_conflict(prefer, track, file_mtime):
    """Return 'push' (file -> Plex) or 'pull' (Plex -> file)."""
    if prefer == "file":
        return "push"
    if prefer == "plex":
        return "pull"
    rated_at = getattr(track, "lastRatedAt", None)
    if rated_at is None:
        return "push"
    try:
        file_time = datetime.datetime.fromtimestamp(file_mtime)
        return "pull" if rated_at > file_time else "push"
    except TypeError:
        return "push"


# -------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Two-way sync of foobar2000 STARS tags and Plex ratings.")
    ap.add_argument("--config", default=DEFAULT_CONFIG, help="path to config file (default: config.json)")
    ap.add_argument("--dry-run", action="store_true", help="show changes, write nothing")
    ap.add_argument("--force", action="store_true", help="ignore the cache")
    ap.add_argument("--prefer", choices=["newest", "file", "plex"], default="newest")
    ap.add_argument("--backup", metavar="DIR", help="back up files here before rewriting tags")
    ap.add_argument("--only", metavar="TEXT", help="only tracks whose file path contains TEXT")
    ap.add_argument("--keep-removals", action="store_true",
                    help="don't propagate rating removals between the two sides")
    ap.add_argument("--no-pause", action="store_true",
                    help="don't wait for a keypress before closing (used by the GUI)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    tag = cfg["tag_name"]
    to_local = make_path_mapper(cfg["plex_path_prefix"], cfg["local_path_prefix"])

    mode = "DRY RUN" if args.dry_run else "LIVE"
    log_line(f"=== Sync run started ({mode}) "
             f"[prefer={args.prefer}, only={args.only or 'all'}, force={args.force}, "
             f"backup={args.backup or 'off'}, keep_removals={args.keep_removals}] ===")

    cache = {}
    if os.path.exists(CACHE_FILE) and not args.force:
        with open(CACHE_FILE, encoding="utf-8") as f:
            cache = json.load(f)

    log_line("Connecting to Plex...")
    plex = PlexServer(cfg["plex_url"], cfg["plex_token"])
    log_line("Fetching track list (this can take a minute on a big library)...")
    tracks = plex.library.section(cfg["library"]).searchTracks()
    log_line(f"{len(tracks)} tracks in Plex.")

    log = None
    log_writer = None
    if not args.dry_run:
        new_log = not os.path.exists(LOG_FILE)
        log = open(LOG_FILE, "a", newline="", encoding="utf-8")
        log_writer = csv.writer(log)
        if new_log:
            log_writer.writerow(["time", "direction", "path", "old_value", "new_value"])

    stats = dict(in_sync=0, pushed=0, pulled=0, conflicts=0, errors=0,
                 no_change=0, missing=0, unmapped=0)
    try:
        for i, track in enumerate(tracks, 1):
            if i % 2000 == 0:
                log_line(f"  ...{i}/{len(tracks)}")
            try:
                plex_path = track.media[0].parts[0].file
            except (IndexError, AttributeError):
                stats["unmapped"] += 1
                continue
            local = to_local(plex_path)
            if not local:
                stats["unmapped"] += 1
                continue
            if args.only and args.only.lower() not in local.lower():
                continue
            if not os.path.exists(local):
                stats["missing"] += 1
                continue

            key = os.path.normcase(local)
            mtime = os.path.getmtime(local)
            entry = cache.get(key)
            last = entry["synced"] if entry else None   # value both sides agreed on last time
            plex_val = plex_stars(track.userRating)

            # Fast path: file untouched and Plex rating unchanged since last run
            if entry and entry["mtime"] == mtime and plex_val == last:
                stats["in_sync"] += 1
                continue

            file_val = read_stars(local, tag)
            if args.keep_removals:
                file_changed = file_val is not None and file_val != last
                plex_changed = plex_val is not None and plex_val != last
            else:
                # a rating that disappeared (None) counts as a change so it can propagate
                file_changed = file_val != last
                plex_changed = plex_val != last
            label = f"{track.grandparentTitle} - {track.title}"
            new_sync, new_mtime = last, mtime
            action = None

            if file_val == plex_val:
                new_sync = file_val
                stats["in_sync"] += 1
            elif file_changed and not plex_changed:
                action = "push"
            elif plex_changed and not file_changed:
                action = "pull"
            elif file_changed and plex_changed:
                stats["conflicts"] += 1
                action = resolve_conflict(args.prefer, track, mtime)
                log_line(f"  CONFLICT {label}: file {file_val} vs Plex {plex_val} -> "
                         f"{'file wins' if action == 'push' else 'Plex wins'}")
            else:
                stats["no_change"] += 1   # safety net: sides differ but nothing changed

            if action == "push":
                if file_val is None:
                    log_line(f"  REMOVE IN PLEX {label}: rating cleared in file -> clearing Plex rating")
                else:
                    log_line(f"  PUSH {label}: Plex {plex_val} -> {file_val}")
                if not args.dry_run:
                    track.rate(file_val * 2 if file_val is not None else 0)
                    log_writer.writerow([datetime.datetime.now().isoformat(timespec="seconds"),
                                         "file->plex", local,
                                         "removed" if plex_val is None else plex_val,
                                         "removed" if file_val is None else file_val])
                new_sync = file_val
                stats["pushed"] += 1
            elif action == "pull":
                if plex_val is None:
                    log_line(f"  REMOVE IN FILE {label}: rating cleared in Plex -> removing the rating tag")
                else:
                    log_line(f"  PULL {label}: file {file_val} -> {plex_val}")
                if not args.dry_run:
                    try:
                        if args.backup:
                            rel = os.path.splitdrive(local)[1].lstrip("\\/")
                            dest = os.path.join(args.backup, rel)
                            if not os.path.exists(dest):
                                os.makedirs(os.path.dirname(dest), exist_ok=True)
                                shutil.copy2(local, dest)
                        if plex_val is None:
                            remove_stars(local, tag)
                        else:
                            write_stars(local, plex_val, tag)
                        new_mtime = os.path.getmtime(local)
                        log_writer.writerow([datetime.datetime.now().isoformat(timespec="seconds"),
                                             "plex->file", local,
                                             "removed" if file_val is None else file_val,
                                             "removed" if plex_val is None else plex_val])
                    except Exception as e:
                        log_line(f"    ERROR writing {local}: {e}")
                        stats["errors"] += 1
                        continue   # leave cache alone so it retries next run
                new_sync = plex_val
                stats["pulled"] += 1

            cache[key] = {"mtime": new_mtime, "synced": new_sync}
    finally:
        if log:
            log.close()
        if not args.dry_run:
            with open(CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache, f)

    log_line("Done." + (" (dry run, nothing written)" if args.dry_run else ""))
    summary = ", ".join(f"{k}: {v}" for k, v in stats.items())
    log_line(f"  Summary -> {summary}")
    if stats["unmapped"] or stats["missing"]:
        log_line("Note: 'unmapped' or 'missing' above means the path mapping in config.json "
                 "doesn't match your files. See README, \"Path mapping\".")


if __name__ == "__main__":
    exit_code = 0
    try:
        main()
    except SystemExit as e:
        # sys.exit("message") from config errors: show/log it, keep the window open
        if isinstance(e.code, str) and e.code:
            log_line(f"ERROR: {e.code}")
            exit_code = 1
        elif e.code not in (0, None):
            exit_code = e.code if isinstance(e.code, int) else 1
    except Exception as e:
        log_line(f"FATAL ERROR: {type(e).__name__}: {e}")
        exit_code = 1
    # Hold the cmd window open until any key is pressed (skipped with --no-pause)
    if "--no-pause" not in sys.argv:
        print("Press any key to close...")
        try:
            import msvcrt
            msvcrt.getch()
        except ImportError:
            try:
                input()
            except EOFError:
                pass
    sys.exit(exit_code)