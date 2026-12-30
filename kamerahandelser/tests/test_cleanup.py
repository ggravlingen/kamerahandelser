import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import cleanup, db
from tests.make_demo import entry

NOW = datetime(2026, 12, 30, 12, 0, 0)
CUT = (NOW - timedelta(days=42)).timestamp()


def line(days, **kw):
    return json.dumps(entry(NOW - timedelta(days=days), **kw)[1], ensure_ascii=False)


@pytest.fixture
def log(tmp_path):
    p = tmp_path / "ai.jsonl"
    p.write_text("\n".join([line(60), "{trasig gammal", line(43), line(41), "{trasig ny", line(1)]) + "\n")
    p.chmod(0o640)
    return p


def test_trim_log(log, tmp_path):
    assert cleanup.trim_log(log, CUT, 0) == 3
    assert log.read_text().splitlines() == [line(41), "{trasig ny", line(1)]
    assert log.stat().st_mode & 0o777 == 0o640
    assert os.listdir(tmp_path) == ["ai.jsonl"]
    inode = log.stat().st_ino
    assert cleanup.trim_log(log, CUT, 0) == 0 and log.stat().st_ino == inode


def test_unfinished_last_line_is_kept_whole(log):
    with log.open("a") as f:
        f.write(line(0))  # utan radslut
    cleanup.trim_log(log, CUT, 0)
    assert log.read_text().splitlines()[-1] == line(0)


def test_write_in_progress_during_swap(log, monkeypatch):
    """En process som öppnat loggen före bytet skriver klart efter det."""
    writer = log.open("a")
    writer.write(line(0)[:50])
    writer.flush()

    def settle(_):
        writer.write(line(0)[50:] + "\n")
        writer.close()
        with log.open("a") as f:
            f.write(line(0.5) + "\n")
    monkeypatch.setattr(cleanup.time, "sleep", settle)
    cleanup.trim_log(log, CUT)
    assert sorted(log.read_text().splitlines()) == sorted(
        [line(41), "{trasig ny", line(1), line(0), line(0.5)])


def test_interrupted_cleanup_is_finished_next_time(log, tmp_path, monkeypatch):
    def crash(_):
        with (tmp_path / ".ai.jsonl.bak").open("a") as f:
            f.write(line(0) + "\n")
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(cleanup.time, "sleep", crash)
        with pytest.raises(KeyboardInterrupt):
            cleanup.trim_log(log, CUT)
    cleanup.trim_log(log, CUT, 0)
    assert log.read_text().splitlines() == [line(41), "{trasig ny", line(1), line(0)]
    assert os.listdir(tmp_path) == ["ai.jsonl"]


def test_failed_swap_leaves_log_untouched(log, tmp_path, monkeypatch):
    before = log.read_bytes()

    def fail(*_):
        raise OSError(28, "Disken är full")
    monkeypatch.setattr(cleanup.os, "link", fail)
    with pytest.raises(OSError):
        cleanup.trim_log(log, CUT, 0)
    assert log.read_bytes() == before and os.listdir(tmp_path) == ["ai.jsonl"]


def test_no_line_lost_with_concurrent_writer(log):
    """En egen process skriver med >> medan loggen städas flera gånger."""
    total = 400
    script = ("import json,sys\n"
              "for i in range(int(sys.argv[2])):\n"
              "    o = json.loads(sys.argv[3]); o['nr'] = i\n"
              "    with open(sys.argv[1], 'a') as f: f.write(json.dumps(o) + '\\n')\n")
    p = subprocess.Popen([sys.executable, "-c", script, str(log), str(total), line(2)])
    swaps = 0
    while p.poll() is None:
        with log.open("a") as f:
            f.write(line(50) + "\n")
        swaps += cleanup.trim_log(log, CUT, 0.05) > 0
    assert p.returncode == 0 and swaps
    cleanup.trim_log(log, CUT, 0)
    numbers = [json.loads(x).get("nr") for x in log.read_text().splitlines() if x[1] == '"']
    assert sorted(n for n in numbers if n is not None) == list(range(total))


def snap(folder, days, n=1):
    p = folder / f"{entry(NOW - timedelta(days=days))[0]}_{n}.jpg"
    p.write_bytes(b"x")
    return p


def test_trim_snapshots_only_touches_old_snapshots(tmp_path):
    old = [snap(tmp_path, 43, n) for n in range(1, 5)]
    keep = [snap(tmp_path, 41), tmp_path / "semester.jpg", tmp_path / "front_door_20200101.jpg"]
    for p in keep[1:]:
        p.write_bytes(b"x")
        os.utime(p, (0, 0))
    (tmp_path / "under").mkdir()
    keep.append(snap(tmp_path / "under", 99))
    assert cleanup.trim_snapshots(tmp_path, CUT) == 4
    assert not any(p.exists() for p in old) and all(p.exists() for p in keep)


def settings(tmp_path, log_days=42, snapshot_days=42, recordings_days=0):
    return SimpleNamespace(ai_log=str(tmp_path / "ai.jsonl"), snapshots=tmp_path / "s",
                           log_days=log_days, snapshot_days=snapshot_days,
                           recordings=tmp_path / "rec", recordings_days=recordings_days)


def test_wrong_clock_removes_nothing(log, tmp_path):
    (tmp_path / "s").mkdir()
    image, before = snap(tmp_path / "s", 1), log.read_bytes()
    con = db.init(tmp_path / "i.db")
    out = cleanup.run(con, settings(tmp_path), now=NOW.timestamp() + 400 * 86400, settle=0)
    assert (out["lines"], out["images"], out["errors"]) == (0, 0, [])
    assert image.exists() and log.read_bytes() == before


def test_run_index_zero_days_and_errors(log, tmp_path):
    con = db.init(tmp_path / "i.db")
    con.executemany("INSERT INTO events(key,start) VALUES(?,?)", [("a", CUT - 1), ("b", CUT + 1)])
    con.commit()
    before = log.read_bytes()
    assert cleanup.run(con, settings(tmp_path, 0, 0), NOW.timestamp(), 0)["errors"] == []
    assert log.read_bytes() == before
    out = cleanup.run(con, settings(tmp_path), NOW.timestamp(), 0)
    assert out["lines"] == 3 and len(out["errors"]) == 1  # bildmappen saknas
    assert [r[0] for r in con.execute("SELECT key FROM events")] == ["b"]


def clip(root, name):
    p = root / name / "djur" / "a.mp4"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"x")
    return p


def test_recordings(tmp_path):
    root, outside = tmp_path / "rec", clip(tmp_path, "annat")
    old = [clip(root, "2026-12-22"), clip(root, "2025-01-01")]
    keep = [clip(root, n) for n in ("2026-12-23", "2026-12-30", "2020-01-01 semester", "sparat", "2020-13-45")]
    (root / "2020-01-02").symlink_to(outside.parent.parent)
    (root / "2020-01-03").write_text("en fil, ingen mapp")
    con = db.init(tmp_path / "i.db")
    con.executemany("INSERT INTO videos(path,start) VALUES(?,0)",
                    [(p.relative_to(root).as_posix(),) for p in old + keep])
    con.commit()
    out = cleanup.run(con, settings(tmp_path, 0, 0, 7), NOW.timestamp(), 0)
    assert out["days"] == 2 and out["errors"] == []
    assert not any(p.parent.parent.exists() for p in old)
    assert all(p.exists() for p in [*keep, outside, root / "2020-01-02", root / "2020-01-03"])
    assert con.execute("SELECT count(*) FROM videos").fetchone()[0] == len(keep)


def test_recordings_off_and_wrong_clock(tmp_path):
    p = clip(tmp_path / "rec", "2026-12-01")
    con = db.init(tmp_path / "i.db")
    assert cleanup.run(con, settings(tmp_path, 0, 0, 0), NOW.timestamp(), 0)["days"] == 0
    assert cleanup.run(con, settings(tmp_path, 0, 0, 7), NOW.timestamp(), 0)["days"] == 0
    assert p.exists()


def test_recordings_error_is_reported(tmp_path, monkeypatch):
    clip(tmp_path / "rec", "2026-12-01"), clip(tmp_path / "rec", "2026-12-30")

    def fail(_):
        raise OSError(13, "Åtkomst nekad")
    monkeypatch.setattr(cleanup.shutil, "rmtree", fail)
    out = cleanup.run(db.init(tmp_path / "i.db"), settings(tmp_path, 0, 0, 7), NOW.timestamp(), 0)
    assert out["days"] == 0 and out["errors"] == ["Inspelningar 2026-12-01: Åtkomst nekad"]
