import math

import pytest
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtTest import QTest

from snappie import settings
from snappie.annotate import shapes
from snappie.annotate.canvas import Canvas
from snappie.annotate.document import Document
from snappie.annotate.inplace import InPlaceEditor
from snappie.annotate.panels import PropsPanel
from snappie.annotate.window import EditorWindow


@pytest.fixture(autouse=True)
def config(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "SETTINGS", str(tmp_path / "settings.json"))


def document(background="#ffffff", dpr=1.0, size=200):
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(QColor(background))
    img.setDevicePixelRatio(dpr)
    return Document(img)


def rendered(make, dpr, crop=None):
    """The shape over black and over white: pixels that differ let the picture show through."""
    out = []
    for background in ("#000000", "#ffffff"):
        doc = document(background, dpr)
        doc.shapes.append(make())
        doc.crop = crop
        out.append(doc.render())
    return out


def box(cls, x1, y1, x2, y2, **kw):
    s = cls(x1, y1, **kw)
    s.x2, s.y2 = x2, y2
    return s


HIDING = [(shapes.Rect, {"fill": "solid", "width": 1}), (shapes.Rect, {"fill": "solid", "width": 7}),
          (shapes.Redact, {})]


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 1.75, 2.0])
@pytest.mark.parametrize("cls,kw", HIDING)
@pytest.mark.parametrize("offset", [0.0, 0.3, 0.5, 0.7])
def test_hiding_boxes_cover_every_pixel_they_touch(dpr, cls, kw, offset):
    def make():        # drawn from the bottom right: the corners are swapped
        return box(cls, 60.4 + offset, 50.1 + offset, 20 + offset, 15 + offset, color="#3daee9", **kw)
    black, white = rendered(make, dpr)
    r = make().rect()
    for y in range(math.floor(r.top() * dpr), math.ceil(r.bottom() * dpr)):
        for x in range(math.floor(r.left() * dpr), math.ceil(r.right() * dpr)):
            assert black.pixelColor(x, y) == white.pixelColor(x, y) == QColor("#3daee9"), (x, y)


def test_hiding_boxes_at_the_image_edge_outside_it_and_cropped():
    for cls, kw in HIDING:
        black, white = rendered(lambda: box(cls, -30.5, -30.5, 20.5, 20.5, color="#000000", **kw), 1.5)
        assert black.pixelColor(0, 0) == white.pixelColor(0, 0) == QColor("#000000")
        black, white = rendered(lambda: box(cls, 500, 500, 600, 600, color="#3daee9", **kw), 1.5)
        assert black.pixelColor(199, 199) == QColor("#000000")
        assert white.pixelColor(199, 199) == QColor("#ffffff")
        black, white = rendered(lambda: box(cls, 20.3, 20.3, 60.7, 60.7, color="#3daee9", **kw), 1.5,
                                crop=QRect(31, 31, 50, 50))
        assert all(black.pixelColor(i, i) == white.pixelColor(i, i) for i in range(50))


def test_a_color_with_alpha_still_hides():
    for cls, kw in HIDING:
        black, white = rendered(lambda: box(cls, 20, 20, 60, 60, color="#40ff0000", **kw), 1.0)
        assert black.pixelColor(40, 40) == white.pixelColor(40, 40) == QColor("#ff0000")


def test_solid_ellipse_hides_its_inside_but_not_its_corners():
    black, white = rendered(lambda: box(shapes.Ellipse, 20.3, 20.3, 90.6, 70.6, width=1, fill="solid"), 1.0)
    for x in range(23, 88):
        assert black.pixelColor(x, 45) == white.pixelColor(x, 45), x
    assert black.pixelColor(21, 21) != white.pixelColor(21, 21)       # the corners stay visible


def test_translucent_and_no_fill_are_as_before():
    for cls in (shapes.Rect, shapes.Ellipse):
        for fill, seen in (("translucent", 175), (True, 175), ("", 255), (False, 255)):
            black, white = rendered(lambda: box(cls, 20, 20, 100, 100, color="#ff0000", fill=fill), 1.0)
            diff = white.pixelColor(60, 60).green() - black.pixelColor(60, 60).green()
            assert abs(diff - seen) <= 1, (cls, fill)


def test_clicking_inside_selects_filled_shapes_only():
    for cls in (shapes.Rect, shapes.Ellipse):
        for fill, part in (("solid", "body"), ("translucent", "body"), ("", None)):
            assert box(cls, 0, 0, 100, 100, fill=fill).hit(QPointF(50, 50), 4) == part


@pytest.mark.parametrize("cls", [shapes.Rect, shapes.Ellipse])
def test_width_doesnt_change_solid_shapes(cls):
    def make(width, fill="solid"):
        return box(cls, 50, 50, 100, 100, color="#3daee9", width=width, fill=fill)
    thin, thick = make(1), make(40)
    assert rendered(lambda: thin, 1.0) == rendered(lambda: thick, 1.0)
    assert thin.bounds() == thick.bounds()
    for x in range(30, 121):
        assert thin.hit(QPointF(x, 75), 4) == thick.hit(QPointF(x, 75), 4), x
    if cls is shapes.Rect:
        black, white = rendered(lambda: thick, 1.0)
        for x, hidden in ((49, False), (50, True), (99, True), (100, False)):      # exactly what was drawn
            assert (black.pixelColor(x, 75) == white.pixelColor(x, 75)) == hidden, x
    assert rendered(lambda: make(1, "translucent"), 1.0) != rendered(lambda: make(40, "translucent"), 1.0)


def test_solid_fill_hides_the_width_and_keeps_its_value():
    doc = document()
    canvas = Canvas(doc)
    canvas.set_prop("width", 9)
    for tool in ("rect", "ellipse"):
        canvas.set_tool(tool)
        for fill, shown in (("", True), ("translucent", True), ("solid", False)):
            canvas.set_prop("fill", fill)
            assert ("width" in canvas.active_props()[0]) == shown
        canvas.bump(5)                 # mouse wheel
        assert canvas.props.width == settings.get("annot.width") == 9
    shape = shapes.make("rect", QPointF(0, 0), canvas.props.values("rect"))
    assert (shape.width, shape.fill) == (9, "solid")
    doc.modify(lambda: doc.shapes.append(shape))
    canvas.set_tool("select")
    canvas.select(shape)               # the same for a selected shape
    canvas.bump(5)
    assert shape.width == 9 and "width" not in canvas.active_props()[0]
    canvas.set_prop("fill", "translucent")
    canvas.bump(5)
    assert shape.width == 14
    canvas.set_tool("arrow")           # other tools aren't affected by the fill
    canvas.set_prop("fill", "solid")
    assert "width" in canvas.active_props()[0]


@pytest.mark.parametrize("screen_width", [1100, 420])       # in one row, and wrapped
@pytest.mark.parametrize("dragged", [False, True])
def test_overlay_fill_buttons_stay_under_the_pointer(screen_width, dragged):
    settings.save(**{"annot.tool": "rect"})

    class Screen:
        def geometry(self):
            return QRect(0, 0, screen_width, 700)
    img = QImage(screen_width, 700, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    ed = InPlaceEditor(Screen(), img, QRect(screen_width // 2 - 100, 100, 200, 200))
    try:
        ed.resize(screen_width, 700)
        ed.show()
        ed._place_panels(force=True)
        if dragged:
            ed.tools.drag.emit(QPoint(30, 40))
        solid, width = ed.props.fills["solid"], ed.props.groups["width"]
        at = solid.mapTo(ed, solid.rect().center())
        for mode in ("solid", "", "solid"):
            assert ed.childAt(at) is solid
            QTest.mouseClick(solid, Qt.MouseButton.LeftButton)
            assert ed.canvas.props.fill == mode
            assert solid.mapTo(ed, solid.rect().center()) == at
            assert any(w.isVisibleTo(ed.props) for w in width) == (mode != "solid")
        assert not ed.doc.shapes
        ed.canvas.set_tool("redact")           # no empty space for tools without a fill
        assert ed.props.reserved == []
    finally:
        ed.close()


@pytest.mark.parametrize("saved,mode", [(True, "translucent"), (False, ""), (None, ""), ("solid", "solid"),
                                        ("translucent", "translucent"), ("", ""), ("bogus", ""), (1, ""), ([], "")])
def test_saved_fill(saved, mode):
    settings.set("annot.fill", saved)
    assert Canvas(document()).props.fill == mode


def test_fill_is_remembered_and_can_be_undone():
    doc = document()
    canvas = Canvas(doc)
    doc.modify(lambda: doc.shapes.append(box(shapes.Rect, 10, 10, 50, 50)))
    canvas.set_tool("select")
    canvas.select(doc.shapes[0])
    canvas.set_prop("fill", "solid")
    assert doc.shapes[0].fill == "solid"
    assert settings.get("annot.fill") == "solid"
    doc.undo()
    assert doc.shapes[0].fill == ""
    doc.redo()
    assert doc.shapes[0].fill == "solid"
    again = Canvas(document())
    for tool in ("rect", "ellipse"):
        assert shapes.make(tool, QPointF(0, 0), again.props.values(tool)).fill == "solid"


def test_overlay_fill_buttons(qapp):
    from PyQt6.QtWidgets import QWidget
    parent = QWidget()
    canvas = Canvas(document(), inplace=True)
    panel = PropsPanel(parent)
    panel.changed.connect(canvas.set_prop)

    def sync():
        panel.show_props(canvas.active_kind(), *canvas.active_props())
    canvas.selection_changed.connect(sync)
    canvas.set_tool("rect")

    def checked():
        return [m for m, b in panel.fills.items() if b.isChecked()]
    assert checked() == []
    for click, mode in (("solid", "solid"), ("translucent", "translucent"), ("solid", "solid"), ("solid", "")):
        panel.fills[click].click()
        assert canvas.props.fill == mode
        assert checked() == ([mode] if mode else [])
    canvas.set_tool("arrow")
    assert not any(b.isVisibleTo(panel) for b in panel.fills.values())


def test_editor_window_fill_list(qapp):
    settings.save(**{"annot.fill": True, "annot.tool": "rect"})       # from an older version
    doc = document()
    win = EditorWindow(doc)
    try:
        assert win.fill_box.currentData() == "translucent"
        win.fill_box.setCurrentIndex(win.fill_box.findData("solid"))
        assert win.canvas.props.fill == "solid"
        assert not any(a.isVisible() for a in win.prop_acts["width"])
        doc.modify(lambda: doc.shapes.append(box(shapes.Ellipse, 10, 10, 50, 50)))
        win.canvas.set_tool("select")
        win.canvas.select(doc.shapes[0])
        assert win.fill_box.currentData() == ""                       # shows the shape's own fill …
        assert win.canvas.props.fill == "solid"                       # … without changing the tool's
        assert all(a.isVisible() for a in win.prop_acts["width"])
        win.fill_box.setCurrentIndex(win.fill_box.findData("solid"))
        assert doc.shapes[0].fill == "solid"
        assert not win.fill_box.focusPolicy() & Qt.FocusPolicy.ClickFocus
    finally:
        doc.revision = win._used       # nothing to save: close without asking
        win.close()
