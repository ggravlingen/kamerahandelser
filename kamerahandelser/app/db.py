import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(
  id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT UNIQUE, size INT, mtime REAL,
  name_start REAL, start REAL, camera TEXT, type TEXT,
  duration REAL, codec TEXT, probed INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, start REAL, camera TEXT,
  camera_name TEXT, sensor_type TEXT, failed INT, real INT, confidence INT,
  category TEXT, title TEXT, description TEXT, animal TEXT, vehicle TEXT, snapshot TEXT);
CREATE TABLE IF NOT EXISTS logs(
  path TEXT PRIMARY KEY, inode INT, offset INT, head BLOB, bad INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(
  id TEXT PRIMARY KEY, ts REAL, day TEXT, camera TEXT, camera_name TEXT, category TEXT,
  is_false INT, failed INT, confidence INT, title TEXT, description TEXT,
  event_id INT, video_id INT, search TEXT);
CREATE INDEX IF NOT EXISTS items_ts ON items(ts DESC, id DESC);
"""


def connect(path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def init(path):
    con = connect(path)
    con.executescript(SCHEMA)
    con.commit()
    return con
