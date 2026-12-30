"""Tar bort gamla rader ur AI-loggen, gamla stillbilder och gamla inspelningar.

Loggen skrivs av en annan process (HA:s shell_command) och får inte tappa rader:
  1. De rader som ska vara kvar skrivs till en ny fil bredvid.
  2. Originalet får en reservlänk och byts sedan ut i ett enda steg (os.replace).
  3. En skrivning som pågick under bytet hamnar i originalet. Därför väntar vi en
     stund och flyttar över rader som bara finns där, innan reservlänken tas bort.
Om appen avbryts på vägen finns reservlänken kvar, och steg 3 görs vid nästa städning.
"""
import glob
import os
import re
import shutil
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import ailog

DAY_FOLDER = re.compile(r"(\d{4})-(\d\d)-(\d\d)")
SETTLE = 10  # sekunder som en pågående skrivning får ta


def _time(line: bytes):
    try:
        return max(ailog.to_event(o)[1] for o in ailog.objects(line.decode("utf-8", "replace")))
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        return None


def _split(lines, cutoff):
    """(rader att behålla, antal gamla, nyaste tid). Rader utan tid följer raden före."""
    keep, old, newest, last = [], 0, None, None
    for line in lines:
        if not line.strip():
            continue
        t = _time(line)
        if t is not None:
            last = t
            newest = t if newest is None else max(newest, t)
        if last is not None and last < cutoff:
            old += 1
        else:
            keep.append(line)
    return keep, old, newest


def _sync_dir(folder: Path):
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _merge(backup: Path, log: Path, cutoff):
    """Lägger till de rader som bara finns i reservlänken och tar sedan bort den."""
    present = log.read_bytes() if log.exists() else b""
    known = set(present.split(b"\n"))
    keep, _, _ = _split(backup.read_bytes().split(b"\n"), cutoff)
    late = [line for line in keep if line not in known]
    if late:
        text = b"\n".join(late) + b"\n"
        if present and not present.endswith(b"\n"):
            text = b"\n" + text
        with open(log, "ab", buffering=0) as f:
            f.write(text)
            os.fsync(f.fileno())
    backup.unlink()


def trim_log(path, cutoff, settle=SETTLE) -> int:
    """Tar bort rader äldre än cutoff. Returnerar antalet borttagna."""
    log = Path(os.path.realpath(path))
    backup, new = log.with_name(f".{log.name}.bak"), log.with_name(f".{log.name}.tmp")
    if backup.exists():
        _merge(backup, log, cutoff)
    lines = log.read_bytes().split(b"\n")
    lines.pop()  # en rad utan radslut kan vara halvskriven; den tas med av _merge
    keep, old, newest = _split(lines, cutoff)
    if not old or newest < cutoff:  # allt gammalt tyder på fel klocka: rör inget
        return 0
    st = log.stat()
    try:
        with open(new, "wb") as f:
            os.fchmod(f.fileno(), st.st_mode & 0o7777)
            os.fchown(f.fileno(), st.st_uid, st.st_gid)
            f.write(b"".join(line + b"\n" for line in keep))
            f.flush()
            os.fsync(f.fileno())
        os.link(log, backup)
        os.replace(new, log)
    finally:
        new.unlink(missing_ok=True)
    _sync_dir(log.parent)
    time.sleep(settle)
    _merge(backup, log, cutoff)
    return old


def trim_snapshots(folder: Path, cutoff) -> int:
    """Tar bort stillbilder vars filnamn är äldre än cutoff. Rör inga andra filer."""
    found = []
    with os.scandir(folder) as entries:
        for e in entries:
            m = ailog.SNAP.match(e.name)
            if not m or not e.is_file(follow_symlinks=False):
                continue
            try:
                found.append((datetime.strptime(m["d"] + m["t"], "%Y%m%d%H%M%S").timestamp(), e.path))
            except ValueError:
                pass
    if not found or max(found)[0] < cutoff:
        return 0
    old = [p for t, p in found if t < cutoff]
    for p in old:
        os.unlink(p)
    return len(old)


def trim_recordings(root: Path, oldest: date):
    """Tar bort datummappar (åååå-mm-dd) äldre än oldest. Returnerar (namn, fel)."""
    found = []
    for p in root.iterdir():
        m = DAY_FOLDER.fullmatch(p.name)
        if not m or p.is_symlink() or not p.is_dir():
            continue
        try:
            found.append((date(*map(int, m.groups())), p))
        except ValueError:
            pass
    if not found or max(found)[0] < oldest:
        return [], []
    gone, errors = [], []
    for day, p in sorted(found):
        if day >= oldest:
            break
        try:
            shutil.rmtree(p)
        except OSError as err:
            if p.exists():
                errors.append(f"{p.name}: {err.strerror}")
                continue
        gone.append(p.name)
    return gone, errors


def run(con, settings, now=None, settle=SETTLE) -> dict:
    """Städar enligt inställningarna. 0 dagar betyder att inget tas bort."""
    now = now or time.time()
    out = {"time": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M"),
           "lines": 0, "images": 0, "days": 0, "errors": []}
    if settings.log_days:
        cutoff = now - settings.log_days * 86400
        try:
            for path in sorted(glob.glob(settings.ai_log)):
                out["lines"] += trim_log(path, cutoff, settle)
        except OSError as err:
            out["errors"].append(f"AI-loggen: {err.strerror}")
        newest = con.execute("SELECT max(start) FROM events").fetchone()[0]
        if newest is not None and newest >= cutoff:
            with con:
                con.execute("DELETE FROM events WHERE start<?", (cutoff,))
    if settings.snapshot_days:
        try:
            out["images"] = trim_snapshots(settings.snapshots, now - settings.snapshot_days * 86400)
        except OSError as err:
            out["errors"].append(f"Stillbilderna: {err.strerror}")
    if settings.recordings_days:
        oldest = date.fromtimestamp(now) - timedelta(days=settings.recordings_days)
        try:
            gone, errors = trim_recordings(settings.recordings, oldest)
            out["days"] = len(gone)
            out["errors"] += [f"Inspelningar {e}" for e in errors]
            with con:
                con.executemany("DELETE FROM videos WHERE substr(path,1,11)=?",
                                [(f"{name}/",) for name in gone])
        except OSError as err:
            out["errors"].append(f"Inspelningarna: {err.strerror}")
    print(f"Städning: {out['lines']} loggrader, {out['images']} bilder och "
          f"{out['days']} dagar med inspelningar borttagna."
          + "".join(f" Fel, {e}." for e in out["errors"]), flush=True)
    return out
