"""Bits of App that work without a desktop session."""

from types import SimpleNamespace

from PyQt6.QtGui import QImage

from snappie import app


def test_copy_an_image_from_the_history(qapp, tmp_path, monkeypatch):
    path = str(tmp_path / "shot.png")
    img = QImage(3, 2, QImage.Format.Format_RGB32)
    img.fill(0)
    img.save(path)
    copied = []
    monkeypatch.setattr(app, "copy_image", copied.append)
    host = SimpleNamespace(_clip_until=0)
    app.App._history_action(host, "copy", {"path": path, "kind": "image"})
    assert (copied[0].width(), copied[0].height()) == (3, 2)
    assert host._clip_until > 0
