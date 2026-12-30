import json
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient

from app import db, notify
from app.main import create_app
from app.settings import load, notify_targets
from tests.make_demo import entry


class HA:
    """Låtsas vara Home Assistants API."""

    def __init__(self):
        self.calls, self.broken = [], set()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                target = self.path.rsplit("/", 1)[1]
                outer.calls.append((self.path, self.headers["Authorization"], body))
                self.send_response(400 if target in outer.broken else 200)
                self.end_headers()
                self.wfile.write(b"[]")

            def log_message(self, *_):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/core/api"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def targets(self):
        return [path.rsplit("/", 1)[1] for path, _, _ in self.calls]


class Setup:
    def __init__(self, root, ha, targets):
        self.root, self.ha, self.targets = root, ha, targets
        self.log = root / "config/llm.jsonl"
        self.start()

    def start(self):
        """Som en omstart av appen: nya objekt, samma databas."""
        (self.root / "data/options.json").write_text(json.dumps({
            "recordings_path": str(self.root / "media"), "ai_log": "/config/llm.jsonl",
            "snapshots_path": "/config/www/kamera", "notify": self.targets,
            "cameras": [{"id": "front_door", "name": "Ytterdörr"}]}))
        self.app = create_app(load(self.root / "data/options.json", self.root / "data"),
                              start_indexer=False, allowed=("testclient",))
        self.indexer = self.app.state.indexer

    def add(self, ago=20, **kw):
        stem, e = entry(datetime.now() - timedelta(seconds=ago), **kw)
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return stem

    def update(self):
        con = db.connect(self.root / "data/index.db")
        try:
            self.indexer.update(con)
        finally:
            con.close()


@pytest.fixture
def ha(monkeypatch):
    server = HA()
    monkeypatch.setenv("HA_API_URL", server.url)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "hemlig")
    yield server
    server.server.shutdown()
    server.server.server_close()


@pytest.fixture
def make(tmp_path, ha, monkeypatch):
    monkeypatch.setenv("HA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(notify.socket, "gethostname", lambda: "abc123-kamerahandelser")
    for d in ("data", "media", "config/www/kamera"):
        (tmp_path / d).mkdir(parents=True)
    return lambda *targets: Setup(tmp_path, ha, list(targets) or ["notify.mobile_app_a"])


def test_targets():
    assert notify_targets(["notify.mobile_app_a", " mobile_app_a ", "mobile_app_b", "../x", ""]) \
        == ["mobile_app_a", "mobile_app_b"]
    assert notify_targets(None) == []


def test_content_and_link(make, ha, tmp_path):
    s = make()
    stem = s.add(title="Rådjur på gräsmattan", desc="Ett rådjur går förbi.",
                 animal={"species": ["rådjur"], "size": "medelstor", "color": "brun"})
    (tmp_path / f"config/www/kamera/{stem}_1.jpg").write_bytes(b"x")
    s.update()
    [(path, auth, body)] = ha.calls
    assert path == "/core/api/services/notify/mobile_app_a"
    assert auth == "Bearer hemlig"
    assert body["title"] == "Ytterdörr: Rådjur på gräsmattan"
    assert body["message"] == ("✅ Djur (85%)\n\nEtt rådjur går förbi.\n\n"
                               "🐾 Rådjur (medelstor), brun")
    data = body["data"]
    assert data["url"] == data["clickAction"] == f"/app/abc123_kamerahandelser/{stem}"
    assert data["image"] == f"/local/kamera/{stem}_1.jpg"
    assert data["push"] == {"interruption-level": "active"}
    # länkens nyckel leder till händelsen
    with TestClient(s.app) as c:
        found = c.get(f"/api/items/{stem}").json()
        assert found["title"] == "Rådjur på gräsmattan" and found["waiting"]
        assert c.get("/api/items/finns_inte").status_code == 404
        assert 'data-slug="abc123_kamerahandelser"' in c.get("/").text


def test_which_events(make, ha):
    s = make()
    s.add(cat="tom", real=False)
    s.add(cat="person", ago=700)                    # för gammal
    s.add(cat="djur", ago=30, failed=True)          # misslyckad, men inte person/fordon
    s.update()
    assert ha.calls == []
    s.add(cat="person", ago=15, failed=True)
    s.add(cat="person", ago=10, desc="En person.")
    s.update()
    titles = [b["title"] for _, _, b in ha.calls]
    assert titles == ["Ytterdörr: Person (AI-analys misslyckades)", "Ytterdörr: Kamerahändelse"]
    assert all(b["data"]["push"]["interruption-level"] == "time-sensitive" for _, _, b in ha.calls)
    assert len({b["data"]["tag"] for _, _, b in ha.calls}) == 2


def test_cooldown_and_restart(make, ha):
    s = make()
    s.add(ago=60)
    s.update()
    s.add(ago=50)                       # samma kamera och kategori
    s.add(ago=40, cam="vardagsrum")     # annan kamera
    s.add(ago=30, cat="fordon")         # annan kategori
    s.update()
    assert len(ha.calls) == 3
    s.start()
    s.update()
    assert len(ha.calls) == 3           # inget på nytt efter omstart
    con = db.connect(s.root / "data/index.db")
    con.execute("UPDATE notices SET at=at-1801")
    con.commit()
    s.update()
    assert len(ha.calls) == 3           # den undertryckta kommer inte i efterhand
    s.add(ago=5)
    s.update()
    assert len(ha.calls) == 4
    con.close()


def test_broken_target_is_retried(make, ha):
    s = make("notify.mobile_app_a", "notify.mobile_app_b")
    ha.broken = {"mobile_app_a"}
    s.add()
    s.update()
    assert ha.targets() == ["mobile_app_a", "mobile_app_b"]
    assert "mobile_app_a" in s.indexer.notifier.last_error
    s.update()                          # för tidigt för ett nytt försök
    assert len(ha.calls) == 2
    ha.broken = set()
    s.indexer.notifier.retry_at = 0
    s.update()
    s.indexer.notifier.retry_at = 0
    s.update()
    assert ha.targets() == ["mobile_app_a", "mobile_app_b", "mobile_app_a"]


def test_off_and_unreachable(make, ha, monkeypatch):
    s = make()
    monkeypatch.setenv("HA_API_URL", "http://127.0.0.1:1")
    s.add()
    s.update()                          # får inte stoppa indexeringen
    assert "kontakt" in s.indexer.notifier.last_error
    monkeypatch.setenv("HA_API_URL", ha.url)
    s.targets = []
    s.start()
    s.add(cat="fordon")
    s.update()
    assert ha.calls == []


def test_test_button(make, ha):
    s = make("notify.mobile_app_a", "notify.mobile_app_b")
    ha.broken = {"mobile_app_b"}
    stem = s.add(ago=5000)
    s.update()
    with TestClient(s.app) as c:
        a, b = c.post("/api/notify/test").json()
        assert a == {"target": "notify.mobile_app_a", "error": ""}
        assert "400" in b["error"]
        status = c.get("/api/status").json()["notify"]
        assert status["targets"] == ["notify.mobile_app_a", "notify.mobile_app_b"]
        assert status["last_sent"] and "mobile_app_b" in status["last_error"]
    assert ha.calls[0][2]["data"]["url"].endswith(stem)


def test_image_address(tmp_path, monkeypatch):
    monkeypatch.setenv("HA_CONFIG_DIR", str(tmp_path / "config"))
    media, other = tmp_path / "media", tmp_path / "annat"
    for d in (media / "kamera", other):
        d.mkdir(parents=True)
        (d / "a 1.jpg").write_bytes(b"x")
    assert notify.image_url(media / "kamera", "a 1.jpg", media) == "/media/local/kamera/a%201.jpg"
    assert notify.image_url(media / "kamera", "saknas.jpg", media) is None
    assert notify.image_url(media / "kamera", "", media) is None
    assert notify.image_url(other, "a 1.jpg", media) is None


def test_log_change_wakes_indexer(make, ha):
    s = make()
    s.log.write_text("")
    s.indexer.start()
    try:
        time.sleep(1)
        s.add()
        end = time.time() + 10
        while not ha.calls and time.time() < end:
            time.sleep(0.1)
        assert len(ha.calls) == 1       # långt före det vanliga varvet på 30 s
    finally:
        s.indexer.stop.set()
        s.indexer.join(10)
