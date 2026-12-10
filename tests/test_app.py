"""Headless smoke tests of Graph.py with streamlit.testing (file uploads are simulated by
pre-loading session state the same way `ingest()` does)."""
import os
import sys

import pytest
from streamlit.testing.v1 import AppTest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "Graph.py")
sys.path.insert(0, os.path.join(HERE, ".."))
import color_core as cc  # noqa: E402


def _load(*paths):
    files = [(os.path.basename(p), open(p, "rb").read()) for p in paths]
    return cc.load_inputs(files)


def _app(colors, lighting=None, selected=None):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["app_state"] = "graph"
    at.session_state["colors"] = colors
    at.session_state["lighting_override"] = lighting
    at.session_state["load_warnings"] = []
    if selected:
        at.session_state["selected_color"] = selected
    return at.run()


def _all_markdown(at):
    return "\n".join(m.value for m in at.markdown)


def test_splash_renders():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert "drag Excel files, a .zip, or a folder" in _all_markdown(at)


def _view(at, name):
    at.segmented_control(key="view").set_value(name).run()
    assert not at.exception, at.exception
    return _all_markdown(at)


def test_new_format_all_views():
    colors, _, _ = _load(os.path.join(HERE, "fixtures", "colors.zip"))
    at = _app(colors, selected="OliveDrab")
    assert not at.exception, at.exception
    assert at.segmented_control(key="view").value == "Spectra"    # the graph is the default view
    assert at.segmented_control(key="view").options[0] == "Spectra"
    assert "Reference lighting" in _all_markdown(at)
    md = _view(at, "Summary")
    assert md.count('class="smp"') == 3                           # XE, Band, Cerakote
    assert "Housing (XE)" in md and "Housing (Cerakote)" in md
    assert 'class="hero-sw"' not in md                            # the hero carries no swatches (Matrix has them)
    labels = [p.proto.popover.label for p in at.get("popover")]
    assert not any(l.startswith("Material declaration") for l in labels)   # moved to the header (every view)
    md = _view(at, "Matrix")
    assert md.count("<summary><div class=\"dot\"") == 16          # 4 rows x 4 lights
    _view(at, "Spectra")
    _view(at, "Slideshow")


def test_melon_is_inconclusive():
    colors, _, _ = _load(os.path.join(HERE, "fixtures", "colors.zip"))
    at = _app(colors, selected="Melon")
    assert not at.exception
    assert "Inconclusive" in _view(at, "Summary")


@pytest.mark.parametrize("name", ["Neutrals.xlsx", "3Good3Bad.xlsx", "Metamerism Final.xlsx", "DuskBlue_Study.xlsx"])
def test_legacy_workbooks_still_work(name):
    colors, lighting, _ = _load(os.path.join(HERE, "..", "..", "data", name))
    at = _app(colors, lighting)
    assert not at.exception, at.exception
    assert "Reference lighting" in _all_markdown(at)
    assert "No ΔE table for this color" in _view(at, "Summary")
    assert "No L*a*b* values for this color" in _view(at, "Matrix")
    assert "Reference lighting" in _view(at, "Spectra")


def _popover_labels(at):
    return [p.proto.popover.label for p in at.get("popover")]


def test_slide_snapshot_in_every_data_view():
    colors, _, _ = _load(os.path.join(HERE, "fixtures", "colors.zip"))
    at = _app(colors, selected="OliveDrab")
    assert "Slide snapshot" in _popover_labels(at)                 # Spectra (default)
    at.toggle(key="snap_preview_spectra").set_value(True).run()
    assert not at.exception, at.exception
    assert len(at.get("image")) == 1                                # slide preview rendered
    for view in ("Summary", "Matrix"):
        _view(at, view)
        assert "Slide snapshot" in _popover_labels(at), view
        assert not at.get("color_picker"), view                    # slide colors are the deck's, not editable
    _view(at, "Summary")
    assert at.radio(key="snap_layout").value == "verdict"           # deck slides 54-57 by default
    at.toggle(key="snap_preview_summary").set_value(True).run()
    assert not at.exception, at.exception
    _view(at, "Matrix")
    at.toggle(key="snap_preview_matrix").set_value(True).run()
    assert not at.exception, at.exception


def test_slideshow_builds_a_deck():
    colors, _, _ = _load(os.path.join(HERE, "fixtures", "colors.zip"))
    at = _app(colors, selected="OliveDrab")
    _view(at, "Slideshow")
    at.multiselect(key="ssx_names_w").set_value(["SkyBlue"]).run()
    assert "3 slides" in [b.label for b in at.button if b.label.startswith("Build deck")][0]   # 2 sample cards + 1 graph
    next(b for b in at.button if b.label.startswith("Build deck")).click().run()
    assert not at.exception, at.exception
    show = at.session_state["ssx_built"]["rendered"]
    assert [s.kind for s in show.specs] == ["summary", "summary", "graph"]
    labels = [b.proto.label for b in at.get("download_button")]
    assert "Download PowerPoint" in labels and "Download PNGs (.zip)" in labels


def test_material_declarations_in_every_view():
    colors, _, _ = _load(os.path.join(HERE, "fixtures", "colors.zip"))
    at = _app(colors, selected="OliveDrab")
    for view in ("Spectra", "Summary", "Matrix", "Slideshow"):
        _view(at, view)
        assert "(2 FMDs)" in _popover_labels(at), view                # next to the sample count, on every view
        md = _all_markdown(at)
        assert '<div class="fmdp-title">OliveDrab</div>' in md and "<b>2</b> declarations" in md, view
        assert md.count('<div class="fmdp">') == 1, view                 # one declaration's sheet at a time
    assert any("fmd_pick_OliveDrab" in (p.proto.id or "") for p in at.get("button_group"))   # XE / Band pills
    md = _all_markdown(at)
    assert "XE declaration · sheet FMD_XE" in md and "<span>Housing (XE)</span>" in md   # first sample's first
    assert "<th class=\"num\">Weight %</th>" in md and "Recycled" not in md          # tidy composition table
    at.session_state["fmd_pick_OliveDrab"] = "Band"
    at.run()
    assert not at.exception, at.exception
    assert "Band declaration · sheet FMD_Band" in _all_markdown(at) and "<span>Band</span>" in _all_markdown(at)
    at.session_state["selected_color"] = "Melon"                       # no declarations: no link
    at.run()
    assert not any("FMD" in l for l in _popover_labels(at))


def test_declaration_follows_curve_names_when_trial_names_are_stale():
    from test_core import _dusk, _fmd                       # synthetic DuskBlue: XE curves, GVX trial names
    colors = {"DuskBlue": _dusk("GVX", [_fmd("XE", "GRIVORY GV XE 11107 NAT")])}
    at = _app(colors, selected="DuskBlue")
    assert not at.exception, at.exception
    assert "(1 FMD)" in _popover_labels(at)
    md = _all_markdown(at)
    assert "Housing (GVX_R1_T2)</span>" in md and "Housing (Al_B1)</span>" not in md
    assert "Matched by the spectral curve names" in md
    assert "Check label" not in md


E2E = os.environ.get("COLOR_E2E_DATA", os.path.join(HERE, "fixtures", "e2e"))


@pytest.mark.skipif(not os.path.isdir(E2E), reason="extractor output workbooks not available (set COLOR_E2E_DATA)")
def test_e2e_every_color_and_view():
    paths = sorted(os.path.join(E2E, n) for n in os.listdir(E2E) if n.endswith(".xlsx"))
    colors, lighting, warnings = _load(*paths)
    assert warnings == []
    at = _app(colors, lighting)
    for name in sorted(colors, key=str.lower):
        at.session_state["selected_color"] = name
        at.run()
        for view in ("Spectra", "Summary", "Matrix", "Slideshow"):
            md = _view(at, view)
            assert not at.error, (name, view)
            assert "Check label" not in md, (name, view)
            if colors[name].fmd:
                assert "Not matched to a measured sample" not in md, (name, view)
