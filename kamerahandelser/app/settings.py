"""Inställningar från /data/options.json."""
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Camera:
    id: str
    name: str
    words: list = field(default_factory=list)


@dataclass
class Settings:
    recordings: Path
    ai_log: str
    snapshots: Path
    data: Path
    margin: int = 15
    log_days: int = 0
    snapshot_days: int = 0
    recordings_days: int = 0
    video_regex: str = ""
    cameras: list = field(default_factory=list)
    notify: list = field(default_factory=list)


def ha_path(path: str) -> str:
    """HA:s /config är monterad som /homeassistant i appen."""
    root = os.environ.get("HA_CONFIG_DIR", "/homeassistant")
    return re.sub(r"^/(config|homeassistant)(?=/|$)", lambda _: root, path.strip())


def shown(path) -> str:
    """Sökvägen så som den skrivs i inställningarna."""
    root = os.environ.get("HA_CONFIG_DIR", "/homeassistant")
    return re.sub("^" + re.escape(root) + "(?=/|$)", "/config", str(path))


def notify_targets(values) -> list:
    """Namnen utan "notify.", utan dubbletter."""
    out = []
    for value in values or []:
        name = str(value).strip().removeprefix("notify.")
        if not re.fullmatch(r"[a-z0-9_]+", name):
            print(f"Ogiltig mottagare för notiser ignoreras: {value}", flush=True)
        elif name not in out:
            out.append(name)
    return out


def load(options_file="/data/options.json", data="/data") -> Settings:
    with open(options_file, encoding="utf-8") as f:
        o = json.load(f)
    cameras = []
    for c in o.get("cameras") or []:
        words = [w.strip() for w in (c.get("match") or "").split(",") if w.strip()]
        cameras.append(Camera(c["id"], c.get("name") or c["id"], words))
    regex = o.get("video_regex") or ""
    if regex:
        try:
            re.compile(regex)
        except re.error as err:
            print(f"video_regex är ogiltig och ignoreras: {err}", flush=True)
            regex = ""
    return Settings(
        recordings=Path(ha_path(o.get("recordings_path") or "/media/recordings")),
        ai_log=ha_path(o.get("ai_log") or "/config/llm_debug.jsonl"),
        snapshots=Path(ha_path(o.get("snapshots_path") or "/config/www/kamera")),
        data=Path(data),
        margin=int(o.get("match_margin", 15)),
        log_days=int(o.get("log_days") or 0),
        snapshot_days=int(o.get("snapshot_days") or 0),
        recordings_days=int(o.get("recordings_days") or 0),
        video_regex=regex,
        cameras=cameras,
        notify=notify_targets(o.get("notify")),
    )
