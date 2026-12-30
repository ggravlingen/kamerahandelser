"""ffprobe och miniatyrer."""
import hashlib
import json
import os
import subprocess
import threading
import time
from pathlib import Path

_slots = threading.Semaphore(2)  # skona små maskiner


def probe(path: Path):
    """(längd, codec), eller (None, None) om filen inte går att läsa."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name:format=duration", "-of", "json", f"file:{path}"],
            capture_output=True, timeout=30, check=True).stdout
        info = json.loads(out)
        dur = info.get("format", {}).get("duration")
        streams = info.get("streams") or [{}]
        return (float(dur) if dur not in (None, "N/A") else None), streams[0].get("codec_name")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, None


def thumb(src: Path, cache: Path, seek=0.0):
    """Sökväg till en cachad miniatyr, eller None."""
    st = src.stat()
    name = hashlib.sha1(f"{src}|{st.st_mtime}|{st.st_size}".encode()).hexdigest() + ".jpg"
    out = cache / name
    if out.exists():
        return out
    with _slots:
        if out.exists():
            return out
        cache.mkdir(parents=True, exist_ok=True)
        tmp = cache / f"{name}.{threading.get_ident()}.tmp"
        for at in ([seek, 0.0] if seek else [0.0]):
            try:
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-nostdin", "-y",
                     *(["-ss", str(at)] if at else []),  # -ss ger tom bild för jpg
                     "-i", f"file:{src}",
                     "-frames:v", "1", "-vf", "scale=min(640\\,iw):-2", "-q:v", "5",
                     "-f", "mjpeg", f"file:{tmp}"],
                    capture_output=True, timeout=30, check=True)
                if tmp.exists() and tmp.stat().st_size:
                    os.replace(tmp, out)
                    return out
            except (OSError, subprocess.SubprocessError):
                pass
        tmp.unlink(missing_ok=True)
    return None


def prune(cache: Path, days=90):
    limit = time.time() - days * 86400
    for f in cache.glob("*") if cache.is_dir() else []:
        if f.stat().st_mtime < limit:
            f.unlink(missing_ok=True)
