import glob
import hashlib
import html
import json
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import db, media, stats
from .indexer import Indexer
from .notify import slug
from .settings import load, shown
from .videos import split_quality

INGRESS = "172.30.32.2"
PUBLIC = ("id", "day", "camera", "camera_name", "category", "is_false", "failed", "confidence",
          "title", "description", "species", "video_id", "event_id")


STATIC = Path(__file__).parent / "static"
FRESH = 300  # så länge efter en händelse kan videon fortfarande vara på väg


def index_html() -> str:
    """Startsidan, med innehållets hash i adressen till CSS och JS.

    Då kan webbläsaren aldrig para ihop en ny sida med en gammal cachad fil.
    """
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    for name in ("style.css", "app.js"):
        digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:12]
        page = page.replace(f'"{name}"', f'"{name}?v={digest}"')
    return page.replace('data-slug=""', f'data-slug="{html.escape(slug())}"')


def inside(root: Path, rel: str) -> Path:
    """Sökväg under root som finns, annars 404."""
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise HTTPException(404, "Filen finns inte")
    return path


def image_usage(folder: Path) -> dict:
    """Antal bilder i mappen och hur många byte de tar."""
    count = size = 0
    try:
        with os.scandir(folder) as entries:
            for e in entries:
                if not e.name.lower().endswith((".jpg", ".jpeg", ".png")):
                    continue
                try:
                    if e.is_file(follow_symlinks=False):
                        size += e.stat(follow_symlinks=False).st_size
                        count += 1
                except OSError:  # togs bort under tiden
                    pass
    except OSError:
        pass
    return {"count": count, "bytes": size}


def create_app(settings, start_indexer=True, allowed=(INGRESS, "127.0.0.1")):
    settings.data.mkdir(parents=True, exist_ok=True)
    db_path = settings.data / "index.db"
    db.init(db_path).close()
    indexer = Indexer(settings, db_path)
    thumbs = settings.data / "thumbs"

    @asynccontextmanager
    async def lifespan(_):
        if start_indexer:
            indexer.start()
        yield
        indexer.stop.set()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.indexer = indexer

    @app.middleware("http")
    async def only_ingress(request: Request, call_next):
        if allowed and (request.client is None or request.client.host not in allowed):
            return PlainTextResponse("Endast via Home Assistant", 403)
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    def rows(sql, args=()):
        con = db.connect(db_path)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def one(sql, args=()):
        found = rows(sql, args)
        if not found:
            raise HTTPException(404, "Finns inte")
        return found[0]

    def snaps(name):
        """[(nummer, sökväg)] för händelsens stillbilder."""
        m = re.match(r"^([^/\\]+)_\d(\.jpe?g)$", name or "")
        if not m:
            return []
        found = []
        for n in range(1, 5):
            try:
                found.append((n, inside(settings.snapshots, f"{m[1]}_{n}{m[2]}")))
            except HTTPException:
                pass
        return found

    def clip(v, item):
        offset = max(0.0, item["ts"] - v["start"]) if item["event_id"] else 0.0
        if v["duration"] and offset >= v["duration"]:
            offset = 0.0
        return {"id": v["id"], "path": v["path"], "duration": v["duration"], "codec": v["codec"],
                "size": v["size"], "offset": round(offset, 1),
                "quality": split_quality(v["path"])[1]}

    def video_frame(v):
        return media.thumb(inside(settings.recordings, v["path"]), thumbs,
                           min(2.0, (v["duration"] or 0) / 2))

    def public(r):
        return {k: r[k] for k in PUBLIC} | {
            "time": datetime.fromtimestamp(r["ts"]).strftime("%H:%M:%S")}

    @app.get("/api/items")
    def items(q: str = "", camera: str = "", category: str = "", date_from: str = "",
              date_to: str = "", show_false: bool = False, before: str = "",
              limit: int = Query(60, ge=1, le=200)):
        where, args = ["1"], []
        for col, op, val in (("camera", "=", camera), ("category", "=", category),
                             ("day", ">=", date_from), ("day", "<=", date_to)):
            if val:
                where.append(f"{col}{op}?")
                args.append(val)
        if not show_false:
            where.append("is_false=0")
        for word in q.casefold().split():
            where.append("instr(search,?)>0")
            args.append(word)
        if before:
            ts, _, iid = before.partition("|")
            try:
                args += [float(ts), iid]
            except ValueError:
                raise HTTPException(400, "Ogiltig sidmarkör") from None
            where.append("(ts,id)<(?,?)")
        found = rows(f"SELECT * FROM items WHERE {' AND '.join(where)} "
                     "ORDER BY ts DESC,id DESC LIMIT ?", (*args, limit + 1))
        page = found[:limit]
        cursor = f"{page[-1]['ts']!r}|{page[-1]['id']}" if len(found) > limit else None
        return {"items": [public(r) for r in page], "next": cursor}

    @app.get("/api/items/{iid}")
    def item(iid: str):
        # iid är radens id, eller händelsens nyckel (samma som stillbildernas namn)
        r = one("SELECT * FROM items WHERE id=? OR event_id=(SELECT id FROM events WHERE key=?)",
                (iid, iid))
        out = public(r) | {"snaps": [], "animal": {}, "vehicle": {}, "video": None, "qualities": [],
                           "waiting": not r["video_id"] and time.time() - r["ts"] < FRESH}
        if r["event_id"]:
            e = one("SELECT * FROM events WHERE id=?", (r["event_id"],))
            out |= {"animal": json.loads(e["animal"]), "vehicle": json.loads(e["vehicle"]),
                    "sensor_type": e["sensor_type"], "cost": e["cost"],
                    "snaps": [n for n, _ in snaps(e["snapshot"])]}
        if r["video_id"]:
            v = one("SELECT * FROM videos WHERE id=?", (r["video_id"],))
            out["video"] = clip(v, r)
            group, quality = split_quality(v["path"])
            if quality:
                p = Path(group)
                pair = rows("SELECT * FROM videos WHERE path IN (?,?) ORDER BY path DESC", tuple(
                    p.with_name(f"{p.stem}_{q}{p.suffix}").as_posix() for q in ("lag", "hog")))
                out["qualities"] = [clip(x, r) for x in pair]  # låg först
        return out

    @app.get("/api/filters")
    def filters():
        return {
            "cameras": [dict(r) for r in rows(
                "SELECT camera id, max(camera_name) name FROM items GROUP BY camera ORDER BY name")],
            "categories": [r[0] for r in rows(
                "SELECT category FROM items GROUP BY category ORDER BY count(*) DESC")]}

    @app.get("/api/animals")
    def animals(days: int = Query(30, ge=0, le=3650)):
        """Djurbesök de senaste dagarna, dagens datum inräknat. 0 tar med allt."""
        today = date.today()
        oldest = rows("SELECT min(day) FROM items WHERE event_id IS NOT NULL")[0][0]
        first = min(date.fromisoformat(oldest), today) if oldest else today
        if days:
            first = max(first, today - timedelta(days - 1))
        # En dag extra, så att ett besök som pågick över midnatt räknas på rätt dag.
        found = rows("SELECT ts,camera,species FROM items WHERE category='djur' AND is_false=0 "
                     "AND failed=0 AND event_id IS NOT NULL AND day>=?",
                     ((first - timedelta(1)).isoformat(),))
        return stats.summary(found, first, today)

    def costs():
        """Kostnad för AI-analyserna i dag, 7 dagar, 30 dagar och totalt (0)."""
        midnight = datetime.combine(date.today(), datetime.min.time())
        first = rows("SELECT min(start) FROM events WHERE cost IS NOT NULL")[0][0]
        periods = []
        for days in (1, 7, 30, 0):
            since = (midnight - timedelta(days - 1)).timestamp() if days else 0
            n, total = rows("SELECT count(cost), total(cost) FROM events WHERE start>=?", (since,))[0]
            periods.append({"days": days, "analyses": n, "usd": round(total, 6)})
        return {"since": first and datetime.fromtimestamp(first).strftime("%Y-%m-%d"),
                "periods": periods}

    @app.get("/api/video/{vid}")
    def video(vid: int, download: bool = False):
        path = inside(settings.recordings,
                      one("SELECT path FROM videos WHERE id=?", (vid,))["path"])
        return FileResponse(path, filename=path.name,
                            content_disposition_type="attachment" if download else "inline",
                            headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/poster/{vid}")
    def poster(vid: int):
        """En bildruta ur videon, till skillnad från /api/thumb som helst visar stillbilden."""
        result = video_frame(one("SELECT * FROM videos WHERE id=?", (vid,)))
        if not result:
            raise HTTPException(404, "Ingen bild")
        return FileResponse(result, headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/snap/{eid}/{n}")
    def snap(eid: int, n: int):
        name = one("SELECT snapshot FROM events WHERE id=?", (eid,))["snapshot"]
        path = dict(snaps(name)).get(n)
        if not path:
            raise HTTPException(404, "Bilden finns inte")
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/api/thumb/{iid}")
    def thumb(iid: str):
        r = one("SELECT * FROM items WHERE id=?", (iid,))
        result = None
        if r["event_id"]:
            name = one("SELECT snapshot FROM events WHERE id=?", (r["event_id"],))["snapshot"]
            if found := snaps(name):
                result = media.thumb(found[0][1], thumbs)
        if not result and r["video_id"]:
            result = video_frame(one("SELECT * FROM videos WHERE id=?", (r["video_id"],)))
        if not result:
            raise HTTPException(404, "Ingen bild")
        return FileResponse(result, headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/notify/test")
    def notify_test():
        con = db.connect(db_path)
        try:
            return indexer.notifier.test(con)
        finally:
            con.close()

    @app.get("/api/status")
    def status():
        def count(sql):
            return rows(sql)[0][0]
        samples = rows("SELECT * FROM videos ORDER BY start DESC LIMIT 5")
        logs = glob.glob(settings.ai_log)
        return {
            "recordings": {"path": shown(settings.recordings), "ok": settings.recordings.is_dir()},
            "ai_log": {"path": shown(settings.ai_log),
                       "ok": any(os.access(p, os.R_OK) for p in logs),
                       "bad": count("SELECT coalesce(sum(bad),0) FROM logs")},
            "snapshots": {"path": shown(settings.snapshots), "ok": settings.snapshots.is_dir()},
            "cleanup": {"log_days": settings.log_days, "snapshot_days": settings.snapshot_days,
                        "recordings_days": settings.recordings_days,
                        "last": indexer.cleaned},
            "notify": {"targets": [f"notify.{t}" for t in settings.notify],
                       "last_sent": indexer.notifier.last_sent,
                       "last_error": indexer.notifier.last_error},
            "cost": costs(),
            "videos": count("SELECT count(*) FROM videos"),
            "video_bytes": count("SELECT coalesce(sum(size),0) FROM videos"),
            "images": image_usage(settings.snapshots),
            "unprobed": count("SELECT count(*) FROM videos WHERE probed=0"),
            "events": count("SELECT count(*) FROM events"),
            "linked": count("SELECT count(*) FROM items WHERE event_id IS NOT NULL "
                            "AND video_id IS NOT NULL"),
            "samples": [{"path": v["path"], "camera": v["camera"], "type": v["type"],
                         "start": datetime.fromtimestamp(v["start"]).strftime("%Y-%m-%d %H:%M:%S"),
                         "from_name": v["name_start"] is not None} for v in samples]}

    page = index_html()

    @app.get("/")
    @app.get("/index.html")
    def index():
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    app.mount("/", StaticFiles(directory=STATIC))
    return app


def main():
    import uvicorn
    uvicorn.run(create_app(load()), host="0.0.0.0", port=8099,
                proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
