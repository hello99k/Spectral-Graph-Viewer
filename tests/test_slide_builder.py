"""Slide layout engine (slide_builder.py): layout config -> deck shapes -> PNG / PPTX."""
import io
import os
import sys

import pytest
from pptx import Presentation

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
FIX = os.path.join(HERE, "fixtures")

import color_core as cc  # noqa: E402
import slides as sl  # noqa: E402
import slide_builder as sb  # noqa: E402


@pytest.fixture(scope="module")
def colors():
    with open(os.path.join(FIX, "colors.zip"), "rb") as f:
        c, _, _ = cc.load_inputs([("colors.zip", f.read())])
    return c


@pytest.fixture(scope="module")
def ref():
    return cc.load_reference_lighting(os.path.join(HERE, "..", "reference_lighting.csv"))


OPTS = sl.SlideOptions()


def _summary(colors, els, name="OliveDrab"):
    c = colors[name]
    return sb.summary_shapes(c, sl.display_name(name), els, OPTS, c.trials[0].name, name)


def _texts(shapes):
    return ["".join(t for t, _ in s.runs) for s in shapes if isinstance(s, sl.Text)]


def _centre_x(box):
    return box[0] + box[2] / 2


def _drawn_centre(shapes):
    panel = (sl.CARD_BAR, sl.CARD_CHART)                     # the deck card's fixed chart panel
    b = sb._ink_box([s for s in shapes if getattr(s, "box", None) not in panel])
    return ((b[0] + b[2]) / 2 / sl.SLIDE_W, (b[1] + b[3]) / 2 / sl.SLIDE_H)


def _assert_centred(shapes, card=False):
    """Content centred: on the slide (as the deck's verdict card), or left of the chart panel (deck card)."""
    cx, cy = _drawn_centre(shapes)
    tx, ty = (0.254, 0.536) if card else (0.504, 0.5)
    assert abs(cx - tx) < 0.004 and abs(cy - ty) < 0.004, (cx, cy)


def test_only_deck_elements_and_drop_rules():
    assert set(sb.ELEMENTS) == {"D65", "TL84", "CWF", "LEDB2", "dE", "dM", "passfail", "icons", "verdict",
                                "title", "curves"}
    for e in ("dE", "dM", "passfail", "icons", "verdict", "title"):
        assert sb.allowed(e, "summary") and not sb.allowed(e, "graph")
    for e in ("D65", "TL84", "CWF", "LEDB2", "curves"):
        assert sb.allowed(e, "summary") and sb.allowed(e, "graph")
    cfg, refused = sb.normalize({"graph": {"enabled": True, "elements": ["dE", "TL84", "dM", "TL84", "nope"]},
                                 "summary": {"enabled": False, "elements": ["D65", "dE"]}})
    assert cfg["graph"]["elements"] == ["TL84"]
    assert ("graph", "dE") in refused and ("graph", "dM") in refused and ("graph", "nope") in refused
    assert cfg["summary"]["enabled"] is False and cfg["summary"]["elements"] == ["D65", "dE"]


def test_d65_alone_is_an_empty_column(colors):
    shapes = _summary(colors, ["D65"])
    assert _texts(shapes) == []                         # no number, no ΔE / ΔM label
    assert not any(isinstance(s, (sl.Rule, sl.Picture)) for s in shapes)


def test_de_fills_columns_centred(colors, ref):
    t = colors["OliveDrab"].trials[0]
    shapes = _summary(colors, ["D65", "dE"])
    texts = [s for s in shapes if isinstance(s, sl.Text)]
    assert _texts(shapes) == [f"{t.deltas['D65']['dE']:.2f}", "ΔE, D65"]
    # one column, no chart: centred on the slide, where the deck's full verdict card is centred
    _assert_centred(shapes)
    # several lights with ΔE only: every column gets its value at that same centred height
    shapes = _summary(colors, ["D65", "TL84", "CWF", "dE"])
    vals = [s for s in shapes if isinstance(s, sl.Text) and s.size > 50]
    assert len(vals) == 3 and len({s.box[1] for s in vals}) == 1
    assert _texts(shapes)[1::2] == ["ΔE, D65", "ΔE, TL84", "ΔE, CWF"]
    assert sum(isinstance(s, sl.Rule) for s in shapes) == 2           # rules between the columns


def test_dm_adds_second_row_never_at_d65(colors):
    c = colors["OliveDrab"]
    t = c.trials[0]
    assert _texts(_summary(colors, ["D65", "dE", "dM"])) == _texts(_summary(colors, ["D65", "dE"]))
    shapes = _summary(colors, ["D65", "TL84", "dE", "dM"])
    texts = [s for s in shapes if isinstance(s, sl.Text)]
    assert _texts(shapes) == [f"{t.deltas['D65']['dE']:.2f}", "ΔE, D65",
                              f"{t.deltas['TL84']['dE']:.2f}", "ΔE, TL84", f"{t.mi['TL84']:.2f}", "ΔM"]
    accent = sl.card_accent("Olive Drab", c)
    assert texts[4].box[1] - texts[2].box[1] == sl.CARD_DM_Y - sl.CARD_DE_Y          # ΔM under ΔE, deck spacing
    _assert_centred(shapes)
    assert texts[4].runs[0][1] == accent and texts[5].runs[0][1] == accent     # ΔM in the deck's ΔM color
    # ΔM only: the light columns show ΔM alone, D65 stays empty
    assert _texts(_summary(colors, ["D65", "TL84", "dM"])) == [f"{t.mi['TL84']:.2f}", "ΔM"]


def test_columns_follow_drop_order(colors):
    shapes = _summary(colors, ["CWF", "D65", "dE"])
    assert _texts(shapes)[1::2] == ["ΔE, CWF", "ΔE, D65"]


def test_full_layouts_are_the_deck_card_and_verdict_card(colors):
    c = colors["OliveDrab"]
    t = c.trials[0].name
    card = sl._card_shapes(sl.SlideSpec("card", "OliveDrab", "Olive Drab", trial=t), c, None, OPTS)
    assert _summary(colors, sb.DECK_CARD) == card
    verdict = sl._verdict_shapes(sl.SlideSpec("verdict", "OliveDrab", "Olive Drab", trial=t), c, OPTS)
    assert _summary(colors, sb.DECK_VERDICT) == verdict


def test_icons_and_verdict(colors):
    ev = cc.evaluate_trial(colors["OliveDrab"].trials[0])
    shapes = _summary(colors, ["D65", "TL84", "CWF", "LEDB2", "icons"])
    n_icons = sum(isinstance(s, sl.Picture) for s in shapes)
    expected = (ev["d65_ok"] is not None) + (0 if ev["verdict"].key == "inconclusive" else
                                             sum(v["status"] != "unknown" for v in ev["lights"].values()))
    assert n_icons == expected > 0
    assert _texts(_summary(colors, ["verdict"])) == [ev["verdict"].label]


def test_graph_slide(colors, ref):
    c = colors["OliveDrab"]
    assert sb.graph_shapes(c, "OliveDrab", "Olive Drab", [], ref, OPTS) == []
    (pic,) = sb.graph_shapes(c, "OliveDrab", "Olive Drab", ["curves", "TL84", "CWF"], ref, OPTS, chart_scale=0.25)
    assert isinstance(pic, sl.Picture) and pic.box == sl.GRAPH_BOX
    (pic,) = sb.graph_shapes(c, "OliveDrab", "Olive Drab", ["TL84"], ref, OPTS, chart_scale=0.25)
    assert isinstance(pic, sl.Picture)                                     # lighting alone


def test_plan_and_pptx_export(colors, ref):
    cfg = {"summary": {"enabled": True, "elements": ["title", "D65", "TL84", "dE", "dM"]},
           "graph": {"enabled": True, "elements": ["curves", "D65", "dE"]}}     # dE refused on the graph
    specs = sb.plan(colors, ["SkyBlue", "OliveDrab"], cfg, all_samples=False)
    assert [(s.kind, s.color) for s in specs] == [("summary", "SkyBlue"), ("graph", "SkyBlue"),
                                                   ("summary", "OliveDrab"), ("graph", "OliveDrab")]
    assert specs[1].layout == ("curves", "D65")
    assert "graph + D65" in specs[1].caption
    # disabled and empty slides are left out
    off = {"summary": {"enabled": False, "elements": ["dE"]}, "graph": {"enabled": True, "elements": ["curves"]}}
    assert [s.kind for s in sb.plan(colors, ["OliveDrab"], off)] == ["graph"]
    empty = {"summary": {"enabled": True, "elements": []}, "graph": {"enabled": True, "elements": ["D65"]}}
    assert [s.kind for s in sb.plan(colors, ["OliveDrab"], empty)] == ["graph"]

    r = sb.render_show(specs, colors, ref, OPTS, png_size=(480, 270))
    assert len(r.pngs) == 4
    prs = Presentation(io.BytesIO(r.pptx))
    assert len(prs.slides) == 4
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert "Sky Blue" in texts and "ΔE, D65" in texts and "ΔE, TL84" in texts and "ΔM" in texts
    assert not any("CWF" in t for t in texts)                               # only the dropped lights
    pics = [sh for sh in prs.slides[1].shapes if sh.shape_type == 13]
    assert len(pics) == 1                                                    # the graph


def test_preview_is_fast_and_cached(colors, ref):
    import time
    spec = sb.BuilderSpec("summary", "OliveDrab", "Olive Drab", layout=tuple(sb.DECK_CARD))
    sb.preview_png(spec, colors, ref, OPTS)
    spec2 = sb.BuilderSpec("summary", "OliveDrab", "Olive Drab", layout=tuple(sb.DECK_VERDICT))
    t = time.perf_counter()
    png = sb.preview_png(spec2, colors, ref, OPTS)
    assert png[:4] == b"\x89PNG" and time.perf_counter() - t < 0.5




@pytest.mark.parametrize("els", [["D65", "dE"], ["TL84", "dE", "dM"], ["title"], ["verdict"], ["LEDB2", "dM", "passfail"],
                                 ["title", "D65", "TL84", "dE", "dM", "icons"], ["CWF", "D65", "TL84", "dE", "icons", "verdict"],
                                 sb.DECK_VERDICT])
def test_summary_always_centred(colors, els):
    for name in ("OliveDrab", "SkyBlue"):
        _assert_centred(_summary(colors, els, name))


@pytest.mark.parametrize("els", [["title", "curves"], ["D65", "dE", "curves"], ["title", "TL84", "CWF", "dE", "dM", "curves"]])
def test_summary_with_chart_centred_beside_it(colors, els):
    _assert_centred(_summary(colors, els), card=True)








def test_needs_lock_and_prune():
    assert not sb.ready("icons", []) and sb.ready("icons", ["CWF"])
    assert not sb.ready("dM", ["D65"]) and sb.ready("dM", ["D65", "TL84"])         # no ΔM at D65
    assert not sb.ready("passfail", ["D65"]) and sb.ready("passfail", ["D65", "dE"])
    assert sb.ready("verdict", []) and sb.ready("title", []) and sb.ready("D65", [])
    # removing the last light takes everything that lived in the columns with it
    assert sb.prune(["dE", "dM", "icons", "passfail", "title"]) == (["title"], ["dE", "dM", "icons", "passfail"])
    assert sb.prune(["D65", "dM", "passfail"]) == (["D65"], ["dM", "passfail"])
    cfg, refused = sb.normalize({"summary": {"elements": ["title", "icons"]}})
    assert cfg["summary"]["elements"] == ["title"] and ("summary", "icons") in refused
    for layout in (sb.DECK_CARD, sb.DECK_VERDICT):                                 # the deck layouts are complete
        assert sb.prune(layout) == (list(layout), [])
