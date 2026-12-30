"""Skickar notiser genom Home Assistant, med länk direkt till klippet."""
import json
import os
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

MAX_AGE = 600    # äldre händelser ger aldrig notis, t.ex. efter omstart
RETRY = 30       # sekunder mellan försöken när en mottagare misslyckas
COOLDOWN = {"person": 3, "fordon": 5, "djur": 30, "vegetation": 60, "ljus": 60, "tom": 60}
OTHER = 10       # minuter för övriga kategorier


def slug() -> str:
    """Appens fullständiga slug i HA. Containerns värdnamn är samma, med - i stället för _."""
    return socket.gethostname().replace("-", "_")


def link(key: str) -> str:
    return f"/app/{slug()}/{quote(key, safe='')}"


def image_url(folder: Path, name: str, media=Path("/media")):
    """Adressen som HA-appen hämtar bilden på, eller None om den inte går att nå så."""
    www = Path(os.environ.get("HA_CONFIG_DIR", "/homeassistant")) / "www"
    path = folder / name
    for root, url in ((www, "/local"), (media, "/media/local")):
        if name and path.is_relative_to(root) and path.is_file():
            return f"{url}/{quote(path.relative_to(root).as_posix())}"
    return None


def wanted(e) -> bool:
    if e["failed"]:
        return e["sensor_type"] in ("person", "fordon")
    return e["real"] == 1


def message(e, name, folder) -> dict:
    """Samma innehåll som notisen från klassificeringsscriptet, plus länken."""
    animal, vehicle = json.loads(e["animal"]), json.loads(e["vehicle"])
    if e["failed"]:
        title = f"{name}: {e['sensor_type'].capitalize()} (AI-analys misslyckades)"
        parts = [f"Kameran reagerade på {e['sensor_type']}, men bildanalysen gick inte att "
                 "genomföra. Kontrollera bilden."]
    else:
        title = f"{name}: {e['title'] or 'Kamerahändelse'}"
        parts = [f"✅ {e['category'].capitalize()} ({e['confidence']}%)", e["description"]]
        car = " ".join(str(vehicle[k]) for k in ("color", "model") if vehicle.get(k))
        if plate := vehicle.get("license_plate"):
            car = f"{car} ({plate})".strip()
        if car:
            parts.append(f"🚗 {car}")
        species = animal.get("species")
        if species := ", ".join(map(str, species)) if isinstance(species, list) else species:
            text = f"🐾 {str(species).capitalize()}"
            if animal.get("size"):
                text += f" ({animal['size']})"
            if animal.get("color"):
                text += f", {animal['color']}"
            if animal.get("uncertainty_note"):
                text += f" – {animal['uncertainty_note']}"
            parts.append(text)
    urgent = bool(e["failed"]) or e["category"] == "person"
    url = link(e["key"])
    data = {"url": url, "clickAction": url, "group": e["camera"],
            # egen tagg, så att scriptets notis inte ersätter den här
            "tag": f"kamerahandelser_{e['key'] if e['failed'] else group(e)}",
            "priority": "high" if urgent else "normal",
            "push": {"interruption-level": "time-sensitive" if urgent else "active"}}
    if image := image_url(folder, e["snapshot"]):
        data["image"] = image
    return {"title": title, "message": "\n\n".join(p for p in parts if p), "data": data}


def group(e) -> str:
    return f"{e['camera']}_{e['category']}"


class Notifier:
    def __init__(self, settings):
        self.s = settings
        self.names = {c.id: c.name for c in settings.cameras}
        self.last_sent = self.last_error = None
        self.retry_at = 0.0

    def name(self, e):
        return self.names.get(e["camera"]) or e["camera_name"] or e["camera"]

    def send(self, target, body) -> str:
        """Tom text om det gick bra, annars felet."""
        base = os.environ.get("HA_API_URL", "http://supervisor/core/api")
        req = urllib.request.Request(
            f"{base}/services/notify/{target}", json.dumps(body).encode(),
            {"Authorization": f"Bearer {os.environ.get('SUPERVISOR_TOKEN', '')}",
             "Content-Type": "application/json"})
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=10) as r:
                r.read()
        except urllib.error.HTTPError as err:
            reason = {400: "Home Assistant hittar inte tjänsten eller godtar inte notisen",
                      401: "appen saknar behörighet till Home Assistant",
                      403: "appen saknar behörighet till Home Assistant",
                      404: "tjänsten finns inte"}.get(err.code, "Home Assistant svarade med fel")
            error = f"{reason} ({err.code})"
        except (OSError, ValueError) as err:
            error = f"får ingen kontakt med Home Assistant ({err})"
        else:
            self.last_sent = f"{datetime.now():%Y-%m-%d %H:%M}"
            return ""
        self.last_error = f"{datetime.now():%Y-%m-%d %H:%M} notify.{target}: {error}"
        print(f"Notis misslyckades: {self.last_error}", flush=True)
        return error

    def run(self, con):
        """Beslutar en gång per händelse och skickar det som återstår."""
        if not self.s.notify:
            return
        now = time.time()
        fresh = con.execute(
            "SELECT * FROM events WHERE start>? AND start<=? AND key NOT IN "
            "(SELECT key FROM notices) ORDER BY start", (now - MAX_AGE, now + 60)).fetchall()
        for e in fresh:
            send, grp = wanted(e), None
            if send and not e["failed"]:
                grp = group(e)
                last = con.execute("SELECT max(at) FROM notices WHERE grp=?", (grp,)).fetchone()[0]
                if last and now - last < COOLDOWN.get(e["category"], OTHER) * 60:
                    send, grp = False, None
            con.execute("INSERT INTO notices VALUES(?,?,?,?)",
                        (e["key"], grp, now, json.dumps(self.s.notify if send else [])))
        if fresh:
            con.execute("DELETE FROM notices WHERE at<?", (now - 86400,))
            con.commit()
        elif now < self.retry_at:
            return
        waiting = con.execute(
            "SELECT e.*, n.pending FROM notices n JOIN events e ON e.key=n.key "
            "WHERE n.pending<>'[]' AND e.start>? ORDER BY e.start", (now - MAX_AGE,)).fetchall()
        for e in waiting:
            body = message(e, self.name(e), self.s.snapshots)
            left = json.loads(e["pending"])
            for target in list(left):
                if target not in self.s.notify or not self.send(target, body):
                    left.remove(target)
                    # sparas direkt, så att en omstart inte ger dubbletter
                    con.execute("UPDATE notices SET pending=? WHERE key=?",
                                (json.dumps(left), e["key"]))
                    con.commit()
        self.retry_at = now + RETRY

    def test(self, con):
        """Testnotis till alla, med länk till den senaste händelsen."""
        e = con.execute("SELECT * FROM events ORDER BY start DESC LIMIT 1").fetchone()
        data = {"tag": "kamerahandelser_test"}
        if e:
            data["url"] = data["clickAction"] = link(e["key"])
            if image := image_url(self.s.snapshots, e["snapshot"]):
                data["image"] = image
        body = {"title": "Kamerahändelser: testnotis", "data": data,
                "message": "Tryck för att öppna den senaste händelsen." if e else "Det fungerar."}
        return [{"target": f"notify.{t}", "error": self.send(t, body)} for t in self.s.notify]
