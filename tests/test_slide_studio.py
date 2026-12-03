"""The Slideshow page (slide_studio.py): the slide list model, previews, and building a deck in the app."""
import io
import os
import sys

import pytest
from pptx import Presentation
from streamlit.testing.v1 import AppTest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
APP = os.path.join(HERE, "..", "Graph.py")

import color_core as cc  # noqa: E402
import slides as sl  # noqa: E402
import slide_builder as sb  # noqa: E402
import slide_studio as ssx  # noqa: E402

OPTS = sl.SlideOptions()


@pytest.fixture(scope="module")
def colors():
    with open(os.path.join(HERE, "fixtures", "colors.zip"), "rb") as f:
        c, _, _ = cc.load_inputs([("colors.zip", f.read())])
    return c


@pytest.fixture(scope="module")
def ref():
    return cc.load_reference_lighting(os.path.join(HERE, "..", "reference_lighting.csv"))


def test_clean_seq():
    seq = ssx.clean_seq([{"id": "a", "kind": "summary", "elements": ["dE", "TL84", "dE", "nope", "title"]},
                         {"id": "a", "kind": "graph", "elements": ["dE", "LEDB2", "curves"]},
                         {"kind": "bogus", "elements": []}, "junk"])
    assert [(d["id"], d["kind"], d["elements"]) for d in seq] == [
        ("a", "summary", ["title", "TL84", "dE"]),                                          # deck order
        ("ax", "graph", ["curves", "LEDB2"])]                                               # ΔE refused, id made unique
    assert all(d["samples"] is None and d["rest"] is False for d in seq)
    one = ssx.clean_seq([{"kind": "summary", "elements": ["title"], "samples": [3, 1, 3, 0, True], "rest": True},
                         {"kind": "graph", "elements": ["curves"], "samples": [2]},           # graphs have no samples
                         {"kind": "summary", "elements": ["title"], "sample": 2},             # the older form
                         {"kind": "summary", "elements": ["title"], "samples": [1, 2], "rest": True},  # = every sample
                         {"kind": "summary", "elements": ["title"], "samples": [0], "rest": True}])
    assert [(d["samples"], d["rest"]) for d in one] == [([1, 3], True), (None, False), ([2], False),
                                                        (None, False), (None, False)]
    assert ssx.clean_seq([{"id": "b", "kind": "summary", "elements": ["icons", "passfail"]}])[0]["elements"] == []
    assert ssx.clean_seq(None) == []


def test_cards_repeat_per_sample_graphs_once(colors):
    seq = ssx.clean_seq(ssx.DEFAULT_SEQ + [{"id": "x", "kind": "graph", "elements": ["curves", "TL84"]},
                                           {"id": "e", "kind": "summary", "elements": []}])   # empty: left out
    specs = ssx.plan(colors, ["SkyBlue", "OliveDrab"], seq)
    n_sky = len(colors["SkyBlue"].trials)
    assert n_sky == 2
    assert [(s.kind, s.color) for s in specs[:n_sky + 2]] == [("summary", "SkyBlue")] * n_sky + [("graph", "SkyBlue")] * 2
    assert {s.trial for s in specs[:n_sky]} == {t.name for t in colors["SkyBlue"].trials}
    assert specs[n_sky + 1].layout == ("curves", "TL84")
    assert len(specs) == n_sky + 2 + max(1, len(colors["OliveDrab"].trials)) + 2


def test_unlinked_cards_cover_every_sample():
    linked = {"id": "l", "kind": "summary", "elements": ["title"], "samples": None}
    s1 = {"id": "a", "kind": "summary", "elements": ["title"], "samples": [1], "rest": False}
    s2 = {"id": "b", "kind": "summary", "elements": ["D65", "dE"], "samples": [2], "rest": True}
    graph = {"id": "g", "kind": "graph", "elements": ["curves"]}
    ids = lambda seq, n: [(d["id"], j) for d, j in ssx.expand(seq, n)]
    assert ids([linked, graph], 3) == [("l", 0), ("l", 1), ("l", 2), ("g", None)]
    # split for a 2-sample color: a 3-sample color gives its third sample the last card's design,
    # a 1-sample color only gets the first card
    assert ids([s1, s2, graph], 2) == [("a", 0), ("b", 1), ("g", None)]
    assert ids([s1, s2, graph], 3) == [("a", 0), ("b", 1), ("b", 2), ("g", None)]
    assert ids([s1, s2, graph], 1) == [("a", 0), ("g", None)]
    # cards linked across a gap (shift-click 1 and 3, then Link); the rest of the samples keep their own
    odd = {"id": "o", "kind": "summary", "elements": ["title"], "samples": [1, 3], "rest": False}
    mid = {"id": "m", "kind": "summary", "elements": ["D65"], "samples": [2], "rest": True}
    assert ids([odd, mid], 4) == [("o", 0), ("o", 2), ("m", 1), ("m", 2), ("m", 3)]
    assert ids([odd, mid], 2) == [("o", 0), ("m", 1)]


def test_unlinked_plan(colors):
    seq = ssx.clean_seq([{"id": "a", "kind": "summary", "elements": ["title", "D65", "dE"], "samples": [1]},
                         {"id": "b", "kind": "summary", "elements": list(sb.DECK_VERDICT), "samples": [2], "rest": True}])
    specs = ssx.plan(colors, ["SkyBlue"], seq)
    trials = colors["SkyBlue"].trials
    assert [(s.trial, s.layout) for s in specs] == [(trials[0].name, ("title", "D65", "dE")),
                                                    (trials[1].name, tuple(ssx.ordered("summary", sb.DECK_VERDICT)))]


def test_previews_and_gallery(colors, ref):
    seq = ssx.clean_seq(ssx.DEFAULT_SEQ)
    pv = ssx.previews_for(seq, colors, "SkyBlue", ref, OPTS)
    card, graph = (pv[ssx.design_sig(d)] for d in seq)
    assert [p["label"] for p in card] == [t.label for t in colors["SkyBlue"].trials]       # one per sample
    assert len(graph) == 1 and all(p["url"].startswith("data:image/webp;base64,") for p in card + graph)
    gal = ssx.gallery_for(colors, "SkyBlue", ref, OPTS)
    assert [g["id"] for g in gal] == [g[0] for g in ssx.LOOKS]
    for g in gal:
        assert sb.prune(g["elements"]) == (g["elements"], []) and all(sb.allowed(e, g["kind"]) for e in g["elements"])
    info = ssx.element_info()
    dm = next(i for g in info["summary"] for i in g["items"] if i["id"] == "dM")
    assert dm["needs"]["any"] == ["TL84", "CWF", "LEDB2"]
    assert all(i["needs"] is None for g in info["graph"] for i in g["items"])


def _slideshow(colors, seq=None):
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["app_state"] = "graph"
    at.session_state["colors"] = colors
    at.session_state["lighting_override"] = None
    at.session_state["load_warnings"] = []
    at.session_state["selected_color"] = "SkyBlue"
    if seq is not None:
        at.session_state["ssx_seq"] = seq
        at.session_state["ssx_names"] = ["SkyBlue"]
        at.session_state["ssx_color"] = None
        at.session_state["ssx_chart"] = {"show_norm": True, "show_trunc": False}
    at.run()
    at.segmented_control(key="view").set_value("Slideshow").run()
    assert not at.exception, at.exception
    return at


def test_editor_and_build(colors):
    seq = [{"id": "v", "kind": "summary", "elements": list(sb.DECK_VERDICT)},
           {"id": "g", "kind": "graph", "elements": ["curves", "CWF"]},
           {"id": "c", "kind": "summary", "elements": ["title", "D65", "dE"]}]
    at = _slideshow(colors, seq)
    assert len(at.get("component_instance")) == 1                                  # the visual editor
    assert at.multiselect(key="ssx_names_w").value == ["SkyBlue"]
    assert "Build deck (5 slides)" in [b.label for b in at.button]                 # 2 cards + graph + 2 cards
    next(b for b in at.button if b.label.startswith("Build deck")).click().run()
    assert not at.exception, at.exception
    r = at.session_state["ssx_built"]["rendered"]
    assert [s.kind for s in r.specs] == ["summary", "summary", "graph", "summary", "summary"]
    prs = Presentation(io.BytesIO(r.pptx))
    assert len(prs.slides) == 5
    assert [b.proto.label for b in at.get("download_button")] == ["Download PowerPoint", "Download PNGs (.zip)"]
    at.toggle(key="show_trunc").set_value(True).run()                              # any change: build again
    assert not at.get("download_button") and "Build deck (5 slides)" in [b.label for b in at.button]
    at.segmented_control(key="view").set_value("Summary").run()                    # leaving the view keeps it all
    at.segmented_control(key="view").set_value("Slideshow").run()
    assert at.toggle(key="show_trunc").value is True and at.session_state["ssx_seq"][1]["elements"] == ["curves", "CWF"]
