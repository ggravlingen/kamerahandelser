import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import ailog, db, main, matcher, media, videos
from app.main import create_app, image_usage
from app.settings import load
from tests.make_demo import build, entry

CAMS = [("front_door", ["front_door", "Front Door"]), ("vardagsrum", ["vardagsrum"])]
T = datetime(2026, 12, 30, 22, 31, 31)
TS = T.timestamp()


@pytest.mark.parametrize("path,cam,typ,start", [
    ("2026-12-30/Animal/front_door_20261230_223131.mp4", "front_door", "djur", TS),
    ("2026-12-30/person/Front Door_00_20261230223131.mp4", "front_door", "person", TS),
    ("2026-12-30/Vehicle/22-31-31.mp4", None, "fordon", TS),
    ("2026-12-30/rörelse/vardagsrum/223131.mp4", "vardagsrum", "rörelse", TS),
    ("2026-12-30/Besök/2026-12-30T22:31:31.mkv", None, "besök", TS),
    ("2026-12-30/djur/2026-12-30_klipp.mp4", None, "djur", None),
    *[(f"2026-12-30/djur/{name}_front_door_hogupplost_videostrom.mp4", "front_door", "djur",
       datetime(2026, 12, 30, *clock).timestamp())
      for name, clock in (("223131_456", (22, 31, 31)), ("201231_45", (20, 12, 31)),
                          ("200559_99", (20, 5, 59)), ("000003_7", (0, 0, 3)))],
    ("2026-12-30/klipp.mp4", None, "okänd", None),
    ("2026-12-30/djur/99-99-99.mp4", None, "djur", None),
])
def test_parse(path, cam, typ, start):
    assert videos.parse(Path(path), CAMS) == (cam, typ, start)


def test_parse_regex():
    rx = r"(?P<date>[\d-]+)/(?P<type>\w+)/ch1-(?P<time>\d{6})"
    assert videos.parse(Path("2026-12-30/x/ch1-223131-9.mp4"), CAMS, rx) == (None, "x", TS)


@pytest.fixture
def con(tmp_path):
    c = db.init(tmp_path / "i.db")
    yield c
    c.close()


def put(root, rel, age=100, data=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    os.utime(p, (time.time() - age,) * 2)
    return p


def paths(con):
    return {r[0] for r in con.execute("SELECT path FROM videos")}


def test_scan_pending_removed_and_missing_disk(con, tmp_path):
    root = tmp_path / "rec"
    a = put(root, "2026-12-30/djur/a.mp4")
    b = put(root, "2026-12-30/djur/b.mp4", age=0)
    put(root, "2026-12-30/djur/b.txt")
    pending = {}
    assert videos.scan(con, root, CAMS, pending=pending)
    assert paths(con) == {"2026-12-30/djur/a.mp4"}
    b.write_bytes(b"xx")  # växer fortfarande
    videos.scan(con, root, CAMS, pending=pending)
    assert len(paths(con)) == 1
    videos.scan(con, root, CAMS, pending=pending)
    assert len(paths(con)) == 2
    assert not videos.scan(con, root, CAMS, pending=pending)
    a.unlink()
    assert videos.scan(con, root, CAMS, pending=pending)
    assert paths(con) == {"2026-12-30/djur/b.mp4"}
    root.rename(tmp_path / "borta")
    assert not videos.scan(con, root, CAMS)
    root.mkdir()
    videos.scan(con, root, CAMS)
    assert len(paths(con)) == 1


def test_partial_scan_only_touches_recent(con, tmp_path):
    root = tmp_path / "rec"
    today = f"{datetime.now():%Y-%m-%d}"
    old, new = put(root, "2020-01-01/djur/a.mp4"), put(root, f"{today}/djur/a.mp4")
    videos.scan(con, root, CAMS)
    old.unlink(), new.unlink()
    videos.scan(con, root, CAMS, full=False)
    assert paths(con) == {"2020-01-01/djur/a.mp4"}


def line(minute=0, **kw):
    return json.dumps(entry(T.replace(minute=minute), **kw)[1], ensure_ascii=False)


def n(con):
    return con.execute("SELECT count(*) FROM events").fetchone()[0]


def test_log_incremental_broken_and_rotated(con, tmp_path):
    log = tmp_path / "ai.jsonl"
    log.write_text(line(1) + "\n{trasig\n" + line(2) + "\n" + line(3)[:40])
    assert ailog.read(con, str(log))
    assert n(con) == 2
    assert not ailog.read(con, str(log))
    log.write_text(line(1) + "\n{trasig\n" + line(2) + "\n" + line(3) + "\n")
    ailog.read(con, str(log))
    assert n(con) == 3
    assert con.execute("SELECT bad FROM logs").fetchone()[0] == 1
    log.write_text(line(4))  # roterad, utan radslut
    ailog.read(con, str(log))
    assert n(con) == 4
    with log.open("a") as f:
        f.write("\n" + line(5) + "\n")
    ailog.read(con, str(log))
    assert n(con) == 5


def test_log_time_from_snapshot_and_python_format(con, tmp_path):
    log = tmp_path / "ai.jsonl"
    log.write_text(str(entry(T)[1]) + "\n")
    ailog.read(con, str(log))
    e = con.execute("SELECT * FROM events").fetchone()
    assert e["start"] == TS and e["real"] == 1


def ev(i, t=TS, cam="front_door", cat="djur"):
    return dict(id=i, start=t, camera=cam, category=cat, sensor_type=cat)


def vid(i, t=TS - 5, cam="front_door", typ="djur", dur=20):
    return dict(id=i, start=t, camera=cam, type=typ, duration=dur)


def test_match():
    m = matcher.match
    assert m([ev(1), ev(2, TS + 5)], [vid(9)], 15) == {1: 9, 2: 9}
    assert m([ev(1)], [vid(9, cam="vardagsrum")], 15) == {}
    assert m([ev(1)], [vid(9, TS + 14)], 15) == {1: 9}
    assert m([ev(1)], [vid(9, TS + 16)], 15) == {}
    assert m([ev(1)], [vid(9, TS - 40)], 15) == {}
    assert m([ev(1)], [vid(8, typ="person"), vid(9)], 15) == {1: 9}
    # okänd kamera: bara när det är entydigt
    assert m([ev(1)], [vid(9, cam=None)], 15) == {1: 9}
    assert m([ev(1)], [vid(8, cam=None), vid(9, cam=None)], 15) == {}
    assert m([ev(1), ev(2, cam="vardagsrum")], [vid(9, cam=None)], 15) == {}
    midnight = datetime(2026, 12, 31).timestamp()
    assert m([ev(1, midnight + 3)], [vid(9, midnight - 4)], 15) == {1: 9}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    root = tmp_path_factory.mktemp("demo")
    build(root)
    os.environ["HA_CONFIG_DIR"] = str(root / "config")
    app = create_app(load(root / "data/options.json", root / "data"), start_indexer=False,
                     allowed=("testclient",))
    con = db.connect(root / "data/index.db")
    app.state.indexer.update(con)
    con.close()
    with TestClient(app) as client:
        client.root = root
        yield client


def get(c, **params):
    return c.get("/api/items", params=params).json()["items"]


def test_api_filters_and_search(demo):
    assert len(get(demo)) == 5
    assert len(get(demo, show_false=True)) == 6
    assert [i["category"] for i in get(demo, q="RÅDJUR")] == ["djur"]
    assert len(get(demo, q="djur gräsmatta")) == 1
    assert get(demo, q="radjur") == []
    assert len(get(demo, q="abc123")) == len(get(demo, q="abc 123")) == 1
    assert len(get(demo, camera="vardagsrum")) == 1
    assert sum(i["failed"] for i in get(demo)) == 1
    day = get(demo)[0]["day"]
    assert {i["day"] for i in get(demo, date_from=day, date_to=day)} == {day}


def test_species_on_cards(demo):
    assert {i["category"]: i["species"] for i in get(demo) if i["event_id"]} == {
        "djur": "rådjur", "fordon": "", "person": ""}


def test_upgrade_from_older_items_table(tmp_path):
    """Version 1.0.0 saknade kolumnen species. Händelserna ska finnas kvar."""
    path = tmp_path / "i.db"
    con = db.init(path)
    log = tmp_path / "ai.jsonl"
    log.write_text(json.dumps(entry(T, animal={"species": ["rådjur", "kråka"]})[1]) + "\n")
    ailog.read(con, str(log))
    con.execute("ALTER TABLE items DROP COLUMN species")
    con.execute("PRAGMA user_version=0")
    con.commit()
    con.close()
    con = db.init(path)
    matcher.rebuild(con, 15, {})
    assert con.execute("SELECT species FROM items").fetchone()[0] == "rådjur, kråka"
    con.close()


def test_api_paging(demo):
    seen, cursor = [], ""
    while cursor is not None:
        r = demo.get("/api/items", params={"limit": 2, "before": cursor}).json()
        seen += [i["id"] for i in r["items"]]
        cursor = r["next"]
    assert seen == [i["id"] for i in get(demo)]
    assert demo.get("/api/items", params={"before": "x"}).status_code == 400


def test_api_detail_and_media(demo):
    d = demo.get(f"/api/items/{get(demo, q='rådjur')[0]['id']}").json()
    assert d["snaps"] == [1, 2, 3, 4] and d["animal"]["species"] == ["rådjur"]
    assert d["video"]["offset"] == 3.0 and d["video"]["codec"] == "h264"
    url = f"/api/video/{d['video']['id']}"
    r = demo.get(url, headers={"Range": "bytes=10-19"})
    assert r.status_code == 206 and len(r.content) == 10
    assert r.headers["content-range"].startswith("bytes 10-19/")
    assert "attachment" in demo.get(url + "?download=1").headers["content-disposition"]
    assert demo.get(f"/api/snap/{d['event_id']}/2").status_code == 200
    assert demo.get(f"/api/snap/{d['event_id']}/9").status_code == 404
    for i in get(demo, show_false=True):
        assert demo.get(f"/api/thumb/{i['id']}").headers["content-type"] == "image/jpeg"


def test_thumb_works_for_still_images(demo, tmp_path):
    """Kortet ska visa stillbilden, inte falla tillbaka på videon."""
    image = next((demo.root / "config/www/kamera").glob("*_1.jpg"))
    out = media.thumb(image, tmp_path)
    assert out and out.stat().st_size > 1000


def test_two_qualities_are_one_clip(demo):
    cards = get(demo, q="rådjur")
    assert len(cards) == 1
    d = demo.get(f"/api/items/{cards[0]['id']}").json()
    assert [v["quality"] for v in d["qualities"]] == ["lag", "hog"]
    assert d["video"]["quality"] == "lag" and all(v["size"] and v["offset"] == 3.0 for v in d["qualities"])
    single = demo.get(f"/api/items/{get(demo, q='abc123')[0]['id']}").json()
    assert single["qualities"] == [] and single["video"]["quality"] is None


def test_poster_is_a_frame_from_the_video(demo):
    i = get(demo, q="rådjur")[0]
    r = demo.get(f"/api/poster/{i['video_id']}")
    assert r.headers["content-type"] == "image/jpeg"
    assert r.content != demo.get(f"/api/thumb/{i['id']}").content
    assert demo.get("/api/poster/99999").status_code == 404


def test_primary_quality():
    def names(*paths):
        return sorted(v["path"] for v in videos.primary([{"path": p} for p in paths]))
    assert names("a/x_hog.mp4", "a/x_lag.mp4", "b/x_hog.mp4") == ["a/x_lag.mp4", "b/x_hog.mp4"]
    assert names("a/x_lag.mp4", "a/x_hog.mp4") == ["a/x_lag.mp4"]
    assert len(names("a/1_front_door_hog_klarhet.mp4", "a/1_front_door_lag_klarhet.mp4")) == 2


def test_status(demo):
    s = demo.get("/api/status").json()
    assert s["ai_log"]["path"] == "/config/llm_debug.jsonl"
    assert (s["videos"], s["events"], s["linked"], s["ai_log"]["bad"]) == (7, 5, 5, 1)
    files = [p.stat().st_size for p in (demo.root / "media/recordings").rglob("*.mp4")]
    assert (len(files), s["video_bytes"]) == (7, sum(files))
    images = [p.stat().st_size for p in (demo.root / "config/www/kamera").glob("*.jpg")]
    assert s["images"] == {"count": len(images), "bytes": sum(images)} and len(images) == 20


def test_image_usage(tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"x" * 10)
    (tmp_path / "B.JPEG").write_bytes(b"x" * 5)
    (tmp_path / "anteckning.txt").write_bytes(b"x" * 100)
    (tmp_path / "mapp.jpg").mkdir()
    (tmp_path / "lank.jpg").symlink_to(tmp_path / "a.jpg")
    assert image_usage(tmp_path) == {"count": 2, "bytes": 15}
    assert image_usage(tmp_path / "saknas") == {"count": 0, "bytes": 0}


def test_no_other_files_leak(demo):
    for p in ("/..%2f..%2fconfig%2fsecrets.yaml", "/secrets.yaml", "/%2e%2e/main.py"):
        assert demo.get(p).status_code == 404
    con = db.connect(demo.root / "data/index.db")
    con.execute("INSERT INTO videos(id,path,start) VALUES(999,'../../config/secrets.yaml',0)")
    con.execute("INSERT INTO events(id,key,snapshot) VALUES(999,'x','../../secrets_1.jpg')")
    con.commit()
    try:
        assert demo.get("/api/video/999").status_code == 404
        assert demo.get("/api/snap/999/1").status_code == 404
    finally:
        con.execute("DELETE FROM videos WHERE id=999")
        con.execute("DELETE FROM events WHERE id=999")
        con.commit()
        con.close()


def test_assets_change_address_with_content(demo, tmp_path, monkeypatch):
    """En ny sida får aldrig använda en gammal cachad CSS- eller JS-fil."""
    r = demo.get("/")
    assert r.headers["cache-control"] == "no-store"
    links = re.findall(r'(?:href|src)="((?:style\.css|app\.js)\?v=[0-9a-f]{12})"', r.text)
    assert len(links) == 2
    for link in links:
        assert demo.get("/" + link).status_code == 200
    shutil.copytree(main.STATIC, tmp_path / "static")
    monkeypatch.setattr(main, "STATIC", tmp_path / "static")
    assert main.index_html() == r.text
    with (tmp_path / "static/style.css").open("a") as f:
        f.write("/* ny */")
    assert links[0] not in main.index_html() and links[1] in main.index_html()


def test_only_ingress(demo, tmp_path):
    s = load(demo.root / "data/options.json", tmp_path)
    assert TestClient(create_app(s, False)).get("/api/items").status_code == 403
