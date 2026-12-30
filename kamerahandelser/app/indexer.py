"""Bakgrundstråd som håller indexet uppdaterat."""
import threading
import time
import traceback

from . import ailog, cleanup, db, matcher, media, videos
from .notify import Notifier

INTERVAL = 30
LOG_CHECK = 2  # så ofta kollas om loggen har ändrats, för snabba notiser
FULL_EVERY = 86400
PROBE_BATCH = 40


class Indexer(threading.Thread):
    def __init__(self, settings, db_path):
        super().__init__(daemon=True)
        self.s, self.db_path = settings, db_path
        self.names = {c.id: c.name for c in settings.cameras}
        self.pending, self.last_full, self.stop = {}, 0.0, threading.Event()
        self.cameras = None
        self.cleaned, self.last_clean = None, 0.0
        self.notifier, self.seen = Notifier(settings), None

    def camera_words(self, con):
        cams = {c.id: [c.id, c.name, *c.words] for c in self.s.cameras}
        for (cid,) in con.execute("SELECT DISTINCT camera FROM events WHERE camera<>''"):
            cams.setdefault(cid, [cid])
        return sorted(cams.items())

    def update(self, con, force_full=False):
        """Ett varv. Returnerar True om det finns fler videor att analysera."""
        self.seen = ailog.signature(self.s.ai_log)
        changed = ailog.read(con, self.s.ai_log)
        cams = self.camera_words(con)
        full = (force_full or cams != self.cameras
                or time.time() - self.last_full > FULL_EVERY)
        changed |= videos.scan(con, self.s.recordings, cams, self.s.video_regex,
                               full, self.pending)
        self.cameras = cams
        if full:
            self.last_full = time.time()
            media.prune(self.s.data / "thumbs", self.s.snapshot_days or 90)
        if changed or full:
            matcher.rebuild(con, self.s.margin, self.names)
        self.notifier.run(con)  # före probe, som kan ta tid
        return self.probe(con)

    def probe(self, con):
        rows = con.execute("SELECT * FROM videos WHERE probed=0 ORDER BY start DESC LIMIT ?",
                           (PROBE_BATCH,)).fetchall()
        for r in rows:
            if self.stop.is_set():
                break
            dur, codec = media.probe(self.s.recordings / r["path"])
            start = r["name_start"] if r["name_start"] is not None else r["mtime"] - (dur or 0)
            con.execute("UPDATE videos SET duration=?,codec=?,start=?,probed=1 WHERE id=?",
                        (dur, codec, start, r["id"]))
            con.commit()
        if rows:
            matcher.rebuild(con, self.s.margin, self.names)
        return len(rows) == PROBE_BATCH

    def clean(self, con):
        """Städar en gång per dygn, efter att loggen har lästs in."""
        if time.time() - self.last_clean > FULL_EVERY:
            self.last_clean = time.time()
            self.cleaned = cleanup.run(con, self.s)
            matcher.rebuild(con, self.s.margin, self.names)

    def wait(self, seconds):
        """Väntar till nästa varv, eller tills loggen ändras."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if self.stop.wait(min(LOG_CHECK, left)) \
                    or ailog.signature(self.s.ai_log) != self.seen:
                return

    def run(self):
        con = db.connect(self.db_path)
        while not self.stop.is_set():
            more = False
            try:
                more = self.update(con)
                self.clean(con)
            except Exception:  # tråden ska aldrig dö
                con.rollback()
                traceback.print_exc()
            self.wait(1 if more else INTERVAL)
        con.close()
