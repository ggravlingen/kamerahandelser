"""Hittar inspelningar och tolkar kamera, typ och starttid ur sökvägen."""
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

EXT = {".mp4", ".m4v", ".mov", ".mkv", ".avi", ".webm", ".ts"}
SETTLE = 20  # sekunder utan ändring innan filen räknas som färdig

TYPES = {
    "person": {"person", "personer", "people", "human", "manniska"},
    "fordon": {"fordon", "vehicle", "vehicles", "car", "bil"},
    "djur": {"djur", "animal", "animals", "pet", "dog", "cat"},
    "rörelse": {"rorelse", "motion", "md"},
}
FULL = re.compile(
    r"(?<!\d)(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)[-_T .]*(\d\d)[-_:.]?(\d\d)[-_:.]?(\d\d)")
EPOCH = re.compile(r"(?<!\d)(1[789]\d{8})(?!\d)")
DATE = re.compile(r"(?<!\d)(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)(?!\d)")
CLOCK = re.compile(r"(?<!\d)(\d\d)[-_:.]?(\d\d)[-_:.]?(\d\d)(?!\d)")


def plain(s: str) -> str:
    """Gemener utan accenter: 'Rörelse' -> 'rorelse'."""
    s = unicodedata.normalize("NFKD", s.casefold())
    return "".join(c for c in s if not unicodedata.combining(c))


def squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", plain(s))


QUALITY = re.compile(r"_(lag|hog)$")


def split_quality(path: str):
    """('mapp/namn.mp4', 'lag'|'hog'|None). Samma händelse kan finnas i två kvaliteter."""
    p = Path(path)
    m = QUALITY.search(p.stem)
    return (p.with_name(p.stem[:m.start()] + p.suffix).as_posix(), m[1]) if m else (path, None)


def primary(videos):
    """En video per inspelning. Lågupplöst går först, eftersom den spelas överallt."""
    best = {}
    for v in videos:
        group, quality = split_quality(v["path"])
        if group not in best or quality == "lag":
            best[group] = v
    return list(best.values())


def _stamp(parts):
    try:
        return datetime(*(int(p) for p in parts)).timestamp()
    except ValueError:
        return None


def parse_start(rel: Path):
    stem = rel.stem
    for m in FULL.finditer(stem):
        if ts := _stamp(m.groups()):
            return ts
    if m := EPOCH.search(stem):
        return float(m[1])
    for folder in reversed(rel.parts[:-1]):
        if d := DATE.search(folder):
            # Namnet kan börja med klockslaget: 201231_45_... är 20:12:31, inte ett datum
            for m in (*CLOCK.finditer(stem[:6]), *CLOCK.finditer(DATE.sub(" ", stem))):
                if ts := _stamp(d.groups() + m.groups()):
                    return ts
            break
    return None


def find_camera(text: str, cameras):
    """cameras: [(id, [ord, ...])]. Längsta träffen vinner; oavgjort ger None."""
    hay, best, size = squash(text), set(), 0
    for cid, words in cameras:
        for w in words:
            w = squash(w)
            if w and w in hay:
                if len(w) > size:
                    best, size = {cid}, len(w)
                elif len(w) == size:
                    best.add(cid)
    return best.pop() if len(best) == 1 else None


def known_type(text: str):
    tokens = set(re.split(r"[^a-z]+", plain(text)))
    return next((t for t, words in TYPES.items() if tokens & words), None)


def find_type(rel: Path, cameras):
    folders = [p for p in reversed(rel.parts[:-1])]
    for p in folders + [rel.stem]:
        if t := known_type(p):
            return t
    for p in folders:
        if re.search(r"[^\W\d_]", p) and not DATE.search(p) and not find_camera(p, cameras):
            return p.lower()
    return "okänd"


def parse(rel: Path, cameras, regex=""):
    """Returnerar (kamera, typ, starttid); None där det inte går att avgöra."""
    cam, typ, start = None, None, None
    if regex and (m := re.search(regex, rel.as_posix())):
        g = m.groupdict()
        cam = find_camera(g.get("camera") or "", cameras) or g.get("camera")
        typ = known_type(g.get("type") or "") or g.get("type")
        digits = re.sub(r"\D", "", (g.get("date") or "") + (g.get("time") or ""))
        if len(digits) >= 14:
            start = _stamp((digits[:4], digits[4:6], digits[6:8],
                            digits[8:10], digits[10:12], digits[12:14]))
    return (cam or find_camera(rel.as_posix(), cameras),
            typ or find_type(rel, cameras),
            start if start is not None else parse_start(rel))


def _walk(top: Path):
    for folder, _, files in os.walk(top):
        for name in files:
            if Path(name).suffix.lower() in EXT and not name.startswith("."):
                yield Path(folder) / name


def scan(con, root: Path, cameras, regex="", full=True, pending=None, now=None) -> bool:
    """Synkar tabellen videos med disken. Returnerar True om något ändrats."""
    now = now or time.time()
    pending = pending if pending is not None else {}
    if not root.is_dir():
        return False  # disken saknas tillfälligt: behåll indexet
    if full:
        tops = [root]
    else:
        today = datetime.fromtimestamp(now)
        days = {(today - timedelta(days=d)).strftime("%Y%m%d") for d in (0, 1)}
        tops = [p for p in root.iterdir() if p.is_dir()
                and (m := DATE.search(p.name)) and "".join(m.groups()) in days]
    known = {r["path"]: r for r in con.execute("SELECT * FROM videos")}
    seen, changed = set(), False
    for top in tops:
        for path in _walk(top):
            try:
                st = path.stat()
            except OSError:
                continue
            rel = path.relative_to(root)
            key = rel.as_posix()
            seen.add(key)
            steady = pending.get(key) == st.st_size
            pending[key] = st.st_size
            if st.st_size == 0 or not (now - st.st_mtime >= SETTLE or steady):
                continue
            pending.pop(key, None)
            cam, typ, start = parse(rel, cameras, regex)
            old = known.get(key)
            same = old and old["size"] == st.st_size and old["mtime"] == st.st_mtime
            if same and (old["camera"], old["type"], old["name_start"]) == (cam, typ, start):
                continue
            changed = True
            if same:
                con.execute(
                    "UPDATE videos SET camera=?,type=?,name_start=?,start=? WHERE id=?",
                    (cam, typ, start,
                     start if start is not None else st.st_mtime - (old["duration"] or 0),
                     old["id"]))
            else:
                con.execute(
                    """INSERT INTO videos(path,size,mtime,name_start,start,camera,type)
                       VALUES(?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET
                       size=excluded.size,mtime=excluded.mtime,name_start=excluded.name_start,
                       start=excluded.start,camera=excluded.camera,type=excluded.type,
                       duration=NULL,codec=NULL,probed=0""",
                    (key, st.st_size, st.st_mtime, start,
                     start if start is not None else st.st_mtime, cam, typ))
    if full and known and not seen:
        print("Inspelningsmappen är tom; behåller indexet.", flush=True)
        con.commit()
        return changed
    prefixes = tuple(p.relative_to(root).as_posix() + "/" for p in tops) if not full else ("",)
    for key, row in known.items():
        if key not in seen and prefixes and key.startswith(prefixes):
            con.execute("DELETE FROM videos WHERE id=?", (row["id"],))
            changed = True
    con.commit()
    return changed
