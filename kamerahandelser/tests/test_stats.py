import json
import time
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import ailog, db, matcher, stats
from app.main import create_app
from app.settings import load
from tests.make_demo import entry

T = datetime(2026, 12, 30, 3, 34)


def row(t, species="hare", camera="front_door"):
    return {"ts": t.timestamp(), "camera": camera, "species": species}


def names(rows):
    return [v[0] for v in stats.visits(rows)]


def test_visit_boundary_and_chain():
    gap = timedelta(seconds=stats.GAP)
    assert len(names([row(T), row(T + gap)])) == 1
    assert len(names([row(T), row(T + gap + timedelta(seconds=1))])) == 2
    # Ett djur som stannar kvar är ett besök, även när automationen väntar 10 minuter mellan larmen
    stays = [row(T + timedelta(minutes=10 * n, seconds=20 * n)) for n in range(6)]
    assert len(names(reversed(stays))) == 1


def test_cameras_species_and_unknown():
    assert names([row(T), row(T, camera="ute")]) == ["hare", "hare"]
    assert names([row(T, "rådjur, Hare"), row(T + timedelta(minutes=1), "Rådjur")]) == ["hare", "rådjur"]
    assert names([row(T, ""), row(T, None)]) == ["okänt djur"]
    # En annan art emellan delar inte upp besöket
    assert names([row(T), row(T + timedelta(minutes=5), "räv"), row(T + timedelta(minutes=10))]) == ["hare", "räv"]


def test_midnight_counts_on_first_day():
    late = datetime(2026, 12, 29, 23, 55)
    rows = [row(late), row(late + timedelta(minutes=10))]
    out = stats.summary(rows, date(2026, 12, 29), date(2026, 12, 30))
    assert [d["visits"] for d in out["days"]] == [1, 0]
    assert out["species"][0]["hours"][23] == 1
    assert out["species"][0]["last"] == "2026-12-30 00:05"
    assert stats.summary(rows, date(2026, 12, 30), date(2026, 12, 30))["species"] == []


def test_order_and_totals():
    rows = [row(T + timedelta(days=-n), "räv") for n in range(3)] + [row(T), row(T, "")]
    out = stats.summary(rows, date(2026, 12, 27), date(2026, 12, 30))
    assert [(s["name"], s["visits"], s["known"]) for s in out["species"]] == [
        ("räv", 3, True), ("hare", 1, True), ("okänt djur", 1, False)]
    assert [d["visits"] for d in out["days"]] == [0, 1, 1, 3]
    assert all(sum(s["hours"]) == s["visits"] for s in out["species"])


def test_peak():
    def hours(**k):
        return [k.get(f"h{n}", 0) for n in range(24)]
    assert stats.peak(hours(h3=2, h4=2)) is None          # för få
    assert stats.peak(hours(h3=2, h4=1, h5=2)) == 3
    assert stats.peak(hours(h23=3, h0=1, h1=2)) == 23     # över midnatt
    assert stats.peak([1] * 24) is None                   # ingen tydlig tid


@pytest.fixture
def stockholm(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Stockholm")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_daylight_saving(stockholm):
    # Klockan 03 blir 02 den 25 oktober 2026: två besök en timme isär, båda kl. 02.
    first = datetime(2026, 10, 25, 2, 30).timestamp()
    rows = [{"ts": first + s, "camera": "c", "species": "hare"} for s in (0, 3600)]
    out = stats.summary(rows, date(2026, 10, 25), date(2026, 10, 25))
    assert out["species"][0]["hours"][2] == 2
    assert out["days"] == [{"day": "2026-10-25", "visits": 2}]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_CONFIG_DIR", str(tmp_path / "config"))
    (tmp_path / "config").mkdir()
    (tmp_path / "options.json").write_text(json.dumps({
        "recordings_path": str(tmp_path / "rec"), "ai_log": "/config/log.jsonl",
        "snapshots_path": "/config/snap"}))
    settings = load(str(tmp_path / "options.json"), str(tmp_path / "data"))
    app = create_app(settings, start_indexer=False, allowed=())
    noon = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)

    def add(*events):
        lines = [json.dumps(entry(noon - timedelta(days=ago), **kw)[1]) for ago, kw in events]
        (tmp_path / "config/log.jsonl").write_text("\n".join(lines) + "\n")
        con = db.connect(settings.data / "index.db")
        ailog.read(con, settings.ai_log)
        matcher.rebuild(con, 15, {})
        con.commit()
        con.close()
    c = TestClient(app)
    c.add = add
    return c


def test_api_empty(client):
    out = client.get("/api/animals").json()
    assert out == {"species": [], "days": [{"day": date.today().isoformat(), "visits": 0}]}
    assert client.get("/api/animals?days=-1").status_code == 422


def test_api_period_and_exclusions(client):
    hare = {"animal": {"species": ["hare"]}}
    client.add((0, hare), (6, hare), (7, hare), (29, hare), (30, hare), (40, hare),
               (1, hare | {"real": False}), (2, hare | {"failed": True}), (3, {"cat": "person"}))
    for days, count, length in ((7, 2, 7), (30, 4, 30), (0, 6, 41)):
        out = client.get(f"/api/animals?days={days}").json()
        assert (out["species"][0]["visits"], len(out["days"])) == (count, length)
        assert sum(d["visits"] for d in out["days"]) == count
        assert out["days"][-1]["day"] == date.today().isoformat()
    # Videor utan AI-data räknas inte
    assert [s["name"] for s in out["species"]] == ["hare"]
