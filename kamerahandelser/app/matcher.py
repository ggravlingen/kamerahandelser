"""Kopplar AI-händelser till videor och bygger tidslinjen (tabellen items)."""
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime

from .videos import primary

UNPROBED = 60     # antagen längd tills ffprobe har körts
MAX_LEN = 3600    # längre videor än så söks inte bakåt


def match(events, videos, margin):
    """{event_id: video_id}. Hellre ingen koppling än en osäker."""
    videos = sorted(videos, key=lambda v: v["start"])
    starts = [v["start"] for v in videos]

    def end(v):
        return v["start"] + (v["duration"] or UNPROBED)

    result, guesses = {}, defaultdict(list)
    for e in events:
        t = e["start"]
        near = videos[bisect_left(starts, t - margin - MAX_LEN):bisect_right(starts, t + margin)]
        near = [v for v in near if end(v) + margin >= t]
        sure = [v for v in near if v["camera"] and v["camera"] == e["camera"]]
        if sure:
            result[e["id"]] = min(sure, key=lambda v: (
                not v["start"] <= t <= end(v),
                v["type"] not in (e["category"], e["sensor_type"]),
                abs(v["start"] - t)))["id"]
            continue
        unknown = [v for v in near if not v["camera"]]
        if len(unknown) == 1:
            guesses[unknown[0]["id"]].append(e)
    for vid, evs in guesses.items():
        if len({e["camera"] for e in evs}) == 1:
            result.update({e["id"]: vid for e in evs})
    return result


def _words(*values):
    for v in values:
        if isinstance(v, dict):
            yield from _words(*v.values())
        elif isinstance(v, list):
            yield from _words(*v)
        elif v:
            yield str(v)


def rebuild(con, margin, names):
    events = con.execute("SELECT * FROM events").fetchall()
    videos = primary(con.execute("SELECT * FROM videos").fetchall())
    links = match(events, videos, margin)
    by_id = {v["id"]: v for v in videos}

    def day(ts):
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")

    rows = []
    for e in events:
        animal, vehicle = json.loads(e["animal"]), json.loads(e["vehicle"])
        name = names.get(e["camera"]) or e["camera_name"] or e["camera"]
        plate = str(vehicle.get("license_plate") or "").replace(" ", "")
        vid = links.get(e["id"])
        search = " ".join(_words(
            name, e["category"], e["sensor_type"], e["title"], e["description"], animal,
            vehicle, plate, by_id[vid]["path"] if vid else "")).casefold()
        rows.append((f"e{e['id']}", e["start"], day(e["start"]), e["camera"], name, e["category"],
                     int(e["real"] == 0 and not e["failed"]), e["failed"], e["confidence"],
                     e["title"], e["description"], e["id"], vid, search,
                     ", ".join(_words(animal.get("species")))))
    used = set(links.values())
    for v in videos:
        if v["id"] in used:
            continue
        name = names.get(v["camera"]) or v["camera"] or "Okänd kamera"
        rows.append((f"v{v['id']}", v["start"], day(v["start"]), v["camera"] or "", name, v["type"],
                     0, 0, None, "", "", None, v["id"],
                     f"{name} {v['type']} {v['path']}".casefold(), ""))
    with con:
        con.execute("DELETE FROM items")
        con.executemany("INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
