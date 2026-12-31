"""Skapar exempeldata: python -m tests.make_demo <mapp> [djur]

Med djur läggs fem veckors djurbesök till i loggen, utan bilder och video.
"""
import json
import random
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path


def clip(path, seconds=8, color="darkgreen", codec="libx264"):
    path.parent.mkdir(parents=True, exist_ok=True)
    extra = ["-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color={color}:s=640x360:r=10:d={seconds}", "-vf",
                    "drawbox=x=40+mod(t*70\\,500):y=200:w=60:h=40:color=orange:t=fill",
                    "-c:v", codec, *extra, str(path)], check=True)


def image(path, color="gray"):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=1280x720,"
                    f"colorchannelmixer=rr=0.4:gg=0.6:bb=0.4", "-frames:v", "1", str(path)], check=True)


def entry(t, cam="front_door", cat="djur", real=True, conf=85, desc="", failed=False, **kw):
    stem = f"{cam}_{t:%Y%m%d_%H%M%S}_a8f3c1b2"
    return stem, {
        "ts": (t + timedelta(seconds=17)).astimezone().isoformat(timespec="seconds"),
        "camera_base": cam, "camera_friendly": f"{cam} Hög klarhet",
        "sensor_type": kw.pop("sensor", cat), "trigger_id": "x", "ai_failed": failed,
        "real": None if failed else real, "confidence": conf, "category": cat,
        "vehicle_details": kw.pop("vehicle", {}), "animal_details": kw.pop("animal", {}),
        "ai_title": kw.pop("title", "Kamerahändelse"), "description": desc,
        "cost_usd_est": kw.pop("cost", 0.00276), "image_count": 4, "snapshot": f"/config/www/kamera/{stem}_1.jpg"}


def build(root: Path):
    rec, cfg = root / "media/recordings", root / "config"
    now = datetime.now().replace(microsecond=0)
    base = now.replace(hour=22, minute=31, second=31) - timedelta(days=1)
    data = [
        (base, dict(desc="Ett rådjur rör sig mot vänster över gräsmattan.", title="Rådjur på gräsmattan",
                    animal={"species": ["rådjur"], "size": "medelstor", "color": "brun",
                            "uncertainty_note": "Säker på art baserat på storlek och form."})),
        (base - timedelta(hours=3), dict(cat="fordon", conf=92, desc="En okänd bil svänger in från vägen.",
                    title="Bil på infarten",
                    vehicle={"model": "Volvo V70", "color": "blå", "license_plate": "ABC 123"})),
        (base - timedelta(hours=5), dict(cat="tom", sensor="person", real=False, conf=70,
                    desc="Skuggor rör sig över gräsmattan.", title="Tom scen")),
        (base - timedelta(days=1), dict(cam="vardagsrum", cat="person", conf=96,
                    desc="En person går genom rummet.", title="Person i vardagsrummet")),
        (base - timedelta(days=1, hours=2), dict(cat="person", failed=True, conf=0)),
    ]
    folder = {"djur": "Animal", "fordon": "Vehicle", "person": "Person", "tom": "Person"}
    lines = []
    for t, kw in data:
        stem, e = entry(t, **kw)
        lines.append(json.dumps(e, ensure_ascii=False))
        for n in range(1, 5):
            image(cfg / f"www/kamera/{stem}_{n}.jpg")
        v = t - timedelta(seconds=3)
        name = rec / f"{v:%Y-%m-%d}" / folder[kw.get("cat", "djur")] / f"{e['camera_base']}_{v:%Y%m%d_%H%M%S}"
        if t == base:  # finns i två kvaliteter
            clip(name.with_name(name.name + "_lag.mp4"))
            clip(name.with_name(name.name + "_hog.mp4"), color="purple")
        else:
            clip(name.with_name(name.name + ".mp4"))
    v = base - timedelta(hours=8)
    clip(rec / f"{v:%Y-%m-%d}/Motion/front_door_{v:%Y%m%d_%H%M%S}.mp4", color="navy")
    (cfg / "llm_debug.jsonl").write_text("\n".join(lines) + "\n{trasig rad\n", encoding="utf-8")
    (cfg / "secrets.yaml").write_text("hemligt: 1\n")
    data_dir = root / "data"
    data_dir.mkdir(exist_ok=True)
    (data_dir / "options.json").write_text(json.dumps({
        "recordings_path": str(rec), "ai_log": "/config/llm_debug.jsonl",
        "snapshots_path": "/config/www/kamera", "match_margin": 15,
        "cameras": [{"id": "front_door", "name": "Front Door"},
                    {"id": "vardagsrum", "name": "Vardagsrum"}]}))
    import os
    old = now.timestamp() - 3600
    for f in rec.rglob("*.mp4"):
        os.utime(f, (old, old))


def history(root: Path, days=35):
    """Rådjur i gryningen, hare på natten och någon enstaka räv."""
    rng = random.Random(1)
    today = datetime.now().replace(minute=0, second=0, microsecond=0)
    with open(root / "config/llm_debug.jsonl", "a", encoding="utf-8") as log:
        for n in range(2, days):
            for species, hours, chance in (("rådjur", (3, 4, 4, 5, 21), .7), ("hare", (0, 1, 2, 23), .4),
                                           ("räv", range(24), .1)):
                if rng.random() < chance:
                    t = today.replace(hour=rng.choice(hours)) - timedelta(days=n, seconds=-rng.randrange(3000))
                    for extra in range(rng.randint(1, 3)):  # flera larm under samma besök
                        _, e = entry(t + timedelta(minutes=2 * extra), desc=f"{species.capitalize()} på gräsmattan.",
                                     title=species.capitalize(), animal={"species": [species]})
                        log.write(json.dumps(e, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
    if "djur" in sys.argv[2:]:
        history(Path(sys.argv[1]))
