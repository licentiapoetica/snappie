"""Recording's life cycle with a fake KWin stream and recorder, and what happens to its files."""

import os
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from snappie import cast, recorder, recording

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


class Stream:
    def __init__(self, args, on_node, on_closed, on_error):
        self.on_node, self.open = on_node, True

    def close(self):
        self.open = False


class FakeRecorder:
    size, crop_rect, source_lost = (10, 10), (0, 0, 10, 10), False

    def __init__(self, node, ref, rect, path, **kw):
        self.path = path

    def start(self):
        with open(self.path, "w") as f:
            f.write("x")

    def stop(self):
        pass


@pytest.fixture
def make(monkeypatch, tmp_path):
    """make(output name) -> a Recording about to connect; .ended lists its on_end calls."""
    streams, timers = [], []

    def stream(*args):
        streams.append(Stream(*args))
        return streams[-1]
    monkeypatch.setattr(cast, "CastStream", stream)
    monkeypatch.setattr(recorder, "Recorder", FakeRecorder)
    monkeypatch.setattr(recording, "GLib", SimpleNamespace(
        timeout_add=lambda ms, fn: timers.append(fn), timeout_add_seconds=lambda s, fn: None))

    def build(name="out.mkv"):
        ended = []
        opts = {"container": "mkv", "quality": "good", "audio": False, "codec": "hevc",
                "output": str(tmp_path / name)}
        r = recording.Recording(MagicMock(), SimpleNamespace(win=None, show_cursor=False), opts,
                                lambda path, error: ended.append((path, error)))
        r.codec, r.scale, r.stream_args = "hevc", 1, []
        r.ref = r.rect = (0, 0, 10, 10)
        r._show_controls = lambda: None
        r.ended, r.streams, r.timers = ended, streams, timers
        return r
    return build


# -- stopping --

def test_stop_before_the_stream_is_ready(make):
    r = make()
    r._connect()
    r.stop()
    assert r.ended == [(None, None)]
    assert not r.streams[0].open
    r.streams[0].on_node(5)      # KWin's answer was already on its way
    assert r.rec is None


def test_stop_while_waiting_to_reconnect(make, tmp_path):
    r = make()
    r._connect()
    r.streams[0].on_node(5)
    r.rec.source_lost = True
    r._recorded(r.rec.path)
    assert not r.ended
    r.stop()
    assert r.ended == [(str(tmp_path / "out.mkv"), None)]
    for fn in r.timers:
        fn()
    assert len(r.streams) == 1 and r.rec is None


def test_a_dropped_stream_still_reconnects(make):
    r = make()
    r._connect()
    r.streams[0].on_node(5)
    r.rec.source_lost = True
    r._recorded(r.rec.path)
    r.timers[-1]()
    r.streams[1].on_node(6)
    assert r.rec is not None and not r.ended


# -- files --

@pytest.mark.parametrize("name", ["demo.gif", "demo.mp4", "demo.mkv"])
def test_records_next_to_other_files_not_over_them(make, tmp_path, name):
    for other in ("demo.mkv", "demo.rec.mkv"):
        (tmp_path / other).write_text("precious")
    r = make(name)
    path = r._output_path()
    assert path == str(tmp_path / "demo.rec-2.mkv")
    assert r.final_path == str(tmp_path / name)


def test_the_usual_name_when_it_is_free(make, tmp_path):
    assert make("demo.mp4")._output_path() == str(tmp_path / "demo.mkv")
    assert make("demo.mkv")._output_path() == str(tmp_path / "demo.rec.mkv")


def _segments(r, tmp_path):
    r.path = r._output_path()
    r.parts = [r.path, str(tmp_path / "out.part2.mkv")]
    for p in r.parts:
        with open(p, "w") as f:
            f.write("not a video")


def test_join_without_ffmpeg_keeps_and_reports_every_part(make, tmp_path, monkeypatch):
    monkeypatch.setattr(recorder.shutil, "which", lambda name: None)
    r = make("out.mp4")
    _segments(r, tmp_path)
    r._save()
    (path, error), = r.ended
    assert path == r.parts[0]
    assert "ffmpeg" in error and "out.mkv" in error and "out.part2.mkv" in error
    assert sorted(os.listdir(tmp_path)) == ["out.mkv", "out.part2.mkv"]


@needs_ffmpeg
def test_failed_join_keeps_and_reports_every_part(make, tmp_path):
    r = make("out.mp4")
    _segments(r, tmp_path)
    r._save()
    (path, error), = r.ended
    assert path == r.parts[0] and "out.part2.mkv" in error
    assert sorted(os.listdir(tmp_path)) == ["out.mkv", "out.part2.mkv"]


def test_a_failed_move_still_ends_the_recording(make, tmp_path):
    r = make("out.mkv")
    r.path = r._output_path()
    r.parts = [r.path]
    (tmp_path / "out.rec.mkv").write_text("x")
    (tmp_path / "out.mkv").mkdir()
    r._save()
    (path, error), = r.ended
    assert path == r.path and os.path.exists(path) and error


@needs_ffmpeg
def test_join_and_remux_next_to_an_existing_mkv(make, tmp_path):
    (tmp_path / "out.mkv").write_text("precious")
    r = make("out.mp4")
    r.codec = "mpeg4"
    r.path = r._output_path()
    r.parts = [r.path, str(tmp_path / "out.rec.part2.mkv")]
    for p in r.parts:
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=64x64:d=0.5:r=10",
                        "-c:v", "mpeg4", p], check=True)
    r._save()
    assert r.ended == [(str(tmp_path / "out.mp4"), None)]
    assert (tmp_path / "out.mkv").read_text() == "precious"
    assert sorted(os.listdir(tmp_path)) == ["out.mkv", "out.mp4"]
