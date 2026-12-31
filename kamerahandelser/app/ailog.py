"""Läser AI-loggen (en JSON per händelse) stegvis."""
import ast
import glob
import hashlib
import json
import math
import os
import re
from datetime import datetime

SNAP = re.compile(r"^(?P<stem>.+_(?P<d>\d{8})_(?P<t>\d{6})_[0-9a-fA-F]+)_\d\.jpe?g$")


def _bool(v):
    if isinstance(v, bool) or v is None:
        return v
    return {"true": True, "false": False}.get(str(v).strip().lower())


def _dict(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return {k: x for k, x in v.items() if x not in (None, "", [])} if isinstance(v, dict) else {}


def _text(v):
    return str(v).strip() if v is not None else ""


def _cost(v):
    """Kostnad i USD, eller None om den saknas eller är orimlig."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v >= 0 else None


def objects(line: str):
    """Alla JSON-objekt på raden. Höjer ValueError om raden inte går att tolka."""
    dec, pos, out = json.JSONDecoder(), line.find("{"), []
    if pos < 0:
        raise ValueError("inget objekt")
    try:
        while pos >= 0:
            obj, end = dec.raw_decode(line, pos)
            out.append(obj)
            pos = line.find("{", end)
    except ValueError:
        if out:
            return out
        try:
            obj = ast.literal_eval(line[pos:].strip())  # Python-format från HA-mallar
        except (SyntaxError, ValueError, MemoryError, RecursionError):
            raise ValueError("trasig rad") from None
        if not isinstance(obj, dict):
            raise ValueError("inget objekt")
        out = [obj]
    return out


def to_event(o: dict):
    snap = os.path.basename(_text(o.get("snapshot")))
    m = SNAP.match(snap)
    start = None
    if m:
        try:
            start = datetime.strptime(m["d"] + m["t"], "%Y%m%d%H%M%S").timestamp()
        except ValueError:
            pass
    if start is None:
        start = datetime.fromisoformat(_text(o.get("ts"))).timestamp()
    failed = bool(_bool(o.get("ai_failed")))
    real = _bool(o.get("real"))
    try:
        conf = int(float(o.get("confidence") or 0))
    except (TypeError, ValueError):
        conf = 0
    sensor = _text(o.get("sensor_type")) or "okänd"
    key = m["stem"] if m else hashlib.sha1(
        json.dumps(o, sort_keys=True, default=str).encode()).hexdigest()
    return (key, start, _text(o.get("camera_base")), _text(o.get("camera_friendly")), sensor,
            int(failed), None if real is None else int(real), conf,
            sensor if failed else _text(o.get("category")) or sensor,
            _text(o.get("ai_title")), "" if failed else _text(o.get("description")),
            json.dumps(_dict(o.get("animal_details")), ensure_ascii=False),
            json.dumps(_dict(o.get("vehicle_details")), ensure_ascii=False), snap,
            _cost(o.get("cost_usd_est")))


def signature(pattern: str):
    """Ändras när någon loggfil har ändrats."""
    out = []
    for path in sorted(glob.glob(pattern)):
        try:
            st = os.stat(path)
            out.append((path, st.st_ino, st.st_size, st.st_mtime_ns))
        except OSError:
            pass
    return out


def read(con, pattern: str) -> bool:
    changed = False
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path, "rb") as f:
                st = os.fstat(f.fileno())
                row = con.execute("SELECT * FROM logs WHERE path=?", (path,)).fetchone()
                offset, bad = 0, 0
                if row and row["inode"] == st.st_ino and st.st_size >= row["offset"] \
                        and f.read(len(row["head"])) == row["head"]:
                    offset, bad = row["offset"], row["bad"]
                if st.st_size == offset and row:
                    continue
                f.seek(offset)
                data = f.read()
                f.seek(0)
                head = f.read(256)
        except OSError as err:
            print(f"Kan inte läsa {path}: {err}", flush=True)
            continue
        lines = data.split(b"\n")
        tail = lines.pop()
        used = len(data) - len(tail)
        for raw in lines:
            text = raw.decode("utf-8", "replace").strip()
            if not text:
                continue
            ok, n = _store(con, text)
            changed |= n
            bad += not ok
        if tail.strip():  # sista raden utan radslut: ta den bara om den är hel
            ok, n = _store(con, tail.decode("utf-8", "replace"))
            if ok:
                changed |= n
                used = len(data)
        con.execute("INSERT OR REPLACE INTO logs VALUES(?,?,?,?,?)",
                    (path, st.st_ino, offset + used, head[:offset + used], bad))
    con.commit()
    return changed


def _store(con, text):
    try:
        events = [to_event(o) for o in objects(text)]
    except (ValueError, TypeError, AttributeError, OverflowError, OSError):
        return False, False
    n = 0
    for e in events:
        n += con.execute(
            """INSERT INTO events(key,start,camera,camera_name,sensor_type,failed,real,
               confidence,category,title,description,animal,vehicle,snapshot,cost)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(key) DO UPDATE SET cost=excluded.cost
               WHERE events.cost IS NULL AND excluded.cost IS NOT NULL""", e).rowcount
    return True, n > 0
