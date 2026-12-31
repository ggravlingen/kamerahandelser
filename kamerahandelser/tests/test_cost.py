import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import ailog, db, matcher
from app.main import create_app
from app.settings import load
from tests.make_demo import entry

NOON = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
MIDNIGHT = NOON.replace(hour=0)


def write(path, *events):
    path.write_text("".join(json.dumps(entry(t, **kw)[1]) + "\n" for t, kw in events))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_CONFIG_DIR", str(tmp_path))
    (tmp_path / "options.json").write_text(json.dumps({
        "recordings_path": str(tmp_path / "rec"), "ai_log": "/config/log.jsonl",
        "snapshots_path": "/config/snap"}))
    settings = load(str(tmp_path / "options.json"), str(tmp_path / "data"))
    client = TestClient(create_app(settings, start_indexer=False, allowed=()))

    def read(*events):
        write(tmp_path / "log.jsonl", *events)
        con = db.connect(settings.data / "index.db")
        ailog.read(con, settings.ai_log)
        matcher.rebuild(con, 15, {})
        con.close()
    return client, read


def periods(client):
    return {p["days"]: (p["analyses"], p["usd"]) for p in client.get("/api/status").json()["cost"]["periods"]}


def test_empty(setup):
    client, _ = setup
    assert client.get("/api/status").json()["cost"]["since"] is None
    assert periods(client) == {1: (0, 0), 7: (0, 0), 30: (0, 0), 0: (0, 0)}


def test_periods_start_at_midnight(setup):
    client, read = setup
    second = timedelta(seconds=1)
    edge7, edge30 = MIDNIGHT - timedelta(days=6), MIDNIGHT - timedelta(days=29)
    read((MIDNIGHT, {"cost": .001}), (MIDNIGHT - second, {"cost": .002}),
         (edge7, {"cost": .004}), (edge7 - second, {"cost": .008}),
         (edge30, {"cost": .016}), (edge30 - second, {"cost": .032}))
    assert periods(client) == {1: (1, .001), 7: (3, .007), 30: (5, .031), 0: (6, .063)}
    assert client.get("/api/status").json()["cost"]["since"] == f"{edge30 - second:%Y-%m-%d}"


def test_false_and_failed_count_but_missing_does_not(setup):
    client, read = setup
    read((MIDNIGHT, {"cost": .001, "real": False}), (MIDNIGHT + timedelta(1 / 86400), {"cost": .001, "failed": True}),
         (MIDNIGHT + timedelta(2 / 86400), {"cost": None}))
    assert periods(client)[1] == (2, .002)


def test_detail(setup):
    client, read = setup
    read((NOON, {"cost": .0031}))
    item = client.get("/api/items", params={"show_false": True}).json()["items"][0]
    assert client.get(f"/api/items/{item['id']}").json()["cost"] == .0031


@pytest.mark.parametrize("value,expected", [
    (.0023, .0023), ("0.0023", .0023), (0, 0), (None, None), ("", None), ("okänd", None),
    (-1, None), ("nan", None), ("inf", None), ({}, None)])
def test_values(value, expected):
    assert ailog.to_event(entry(NOON, cost=value)[1])[-1] == expected


def test_upgrade_fills_in_cost(tmp_path):
    """Före 1.7.0 sparades ingen kostnad. Loggen läses om, utan dubbletter eller nya id:n."""
    path, log = tmp_path / "i.db", tmp_path / "log.jsonl"
    write(log, (NOON, {"cost": .002}), (NOON - timedelta(hours=1), {"cost": .003}))
    con = db.init(path)
    ailog.read(con, str(log))
    before = [r[0] for r in con.execute("SELECT id FROM events ORDER BY id")]
    con.execute("ALTER TABLE events DROP COLUMN cost")
    con.commit()
    con.close()
    con = db.init(path)
    assert ailog.read(con, str(log))
    assert [tuple(r) for r in con.execute("SELECT id,cost FROM events ORDER BY id")] == list(zip(before, (.002, .003)))
    con.close()
    con = db.init(path)  # bara en gång
    assert not ailog.read(con, str(log))
    con.close()
