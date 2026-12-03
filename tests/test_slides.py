"""Deck-style slide rendering (slides.py): slide plans, PNG and PPTX output."""
import io
import os
import sys
import zipfile

import pytest
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
DATA = os.path.join(HERE, "..", "..", "data")
FIX = os.path.join(HERE, "fixtures")

import color_core as cc  # noqa: E402
import slides as sl  # noqa: E402


def _read(path):
    with open(path, "rb") as f:
        return f.read()


@pytest.fixture(scope="module")
def fixture_colors():
    colors, _, _ = cc.load_inputs([("colors.zip", _read(os.path.join(FIX, "colors.zip")))])
    return colors


@pytest.fixture(scope="module")
def ref():
    return cc.load_reference_lighting(os.path.join(HERE, "..", "reference_lighting.csv"))


@pytest.fixture(scope="module")
def deck_colors():
    path = os.path.join(DATA, "3Good3Bad.xlsx")
    if not os.path.exists(path):
        pytest.skip("3Good3Bad.xlsx (the deck's own workbook) not available")
    colors, lighting, _ = cc.load_inputs([("3Good3Bad.xlsx", _read(path))])
    return colors, lighting


def _texts(prs):
    return [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame]


def test_deck_sequence_is_slides_32_to_49_without_34_37_40_41():
    nums = [d.number for d in sl.DECK_SLIDES]
    assert nums == [n for n in range(32, 50) if n not in (34, 37, 40, 41)]
    assert len(nums) == 14
    assert set(sl.DECK_EXCLUDED) == {34, 37, 40, 41}
    assert sl.DECK_COLORS == ["Citron", "Fern Green", "Light Purple", "Cirrus Blue", "Coral", "Dust Rose"]
    kinds = {d.number: (d.kind, d.lights) for d in sl.DECK_SLIDES}
    assert kinds[44] == ("graph", ("CWF", "TL84", "LEDB2"))
    assert kinds[47] == ("graph", ("TL84",)) and kinds[48] == ("graph", ("LEDB2",))
    assert [n for n, (k, _) in kinds.items() if k == "card"] == [32, 35, 38, 42, 45, 49]


def test_name_matching():
    loaded = ["CirrusBlue", "Citron", "Coral", "DustRose", "FernGreen", "LightPruple", "OliveDrab"]
    m = sl.default_deck_mapping(loaded)
    assert m == {"Citron": "Citron", "Fern Green": "FernGreen", "Light Purple": "LightPruple",
                 "Cirrus Blue": "CirrusBlue", "Coral": "Coral", "Dust Rose": "DustRose"}
    assert sl.match_color("Coral", ["OliveDrab", "SkyBlue"]) is None
    assert sl.display_name("FernGreen") == "Fern Green"
    assert sl.display_name("Cirrus_Blue") == "Cirrus Blue"


def test_deck_plan_with_the_decks_own_workbook(deck_colors):
    colors, _ = deck_colors
    specs = sl.deck_plan(colors)
    assert [s.deck_number for s in specs] == [d.number for d in sl.DECK_SLIDES]
    assert all(s.kind != "placeholder" for s in specs)
    assert specs[4].title == "Light Purple" and specs[4].color == "LightPruple"


def test_deck_plan_missing_colors(fixture_colors):
    specs = sl.deck_plan(fixture_colors)                     # OliveDrab / SkyBlue / Melon: none in the deck
    assert len(specs) == 14 and all(s.kind == "placeholder" for s in specs)
    assert sl.deck_plan(fixture_colors, missing="skip") == []
    # Stand-in: Citron -> OliveDrab gives one card per sample (XE, Band, Cerakote) + the D65 graph.
    specs = sl.deck_plan(fixture_colors, {"Citron": "OliveDrab"}, missing="skip")
    assert [(s.deck_number, s.kind) for s in specs] == [(32, "card")] * 3 + [(33, "graph")]
    assert [s.note for s in specs[:3]] == ["Housing (XE)", "Band", "Housing (Cerakote)"]
    assert len(sl.deck_plan(fixture_colors, {"Citron": "OliveDrab"}, missing="skip", all_samples=False)) == 2


def test_template_plan(fixture_colors):
    specs = sl.template_plan(fixture_colors, ["SkyBlue", "Melon", "Nope"], ["Summary card", "Graph + D65", "Color matrix"])
    assert [(s.color, s.kind) for s in specs] == [
        ("SkyBlue", "card"), ("SkyBlue", "card"), ("SkyBlue", "graph"), ("SkyBlue", "matrix"),
        ("Melon", "card"), ("Melon", "graph"), ("Melon", "matrix")]
    assert specs[2].lights == ("D65",)


def test_light_columns(ref):
    assert sl.light_columns(ref, ("CWF", "TL84", "LEDB2")) == ["CWF (F2 High-Res)", "TL84 (F11 High-Res)", "LED-B2"]
    assert sl.light_columns(ref, ("D65",)) == ["D65"]
    assert sl.light_columns(None, ("D65",)) == []


def test_spectra_series_normalization(fixture_colors, deck_colors):
    series, ylabel = sl.spectra_series(fixture_colors["OliveDrab"], sl.ChartOptions(normalized=True))
    assert ylabel.startswith("Normalized")
    assert max(float(y.max()) for _, _, y in series) == pytest.approx(1.0)     # joint maximum, like the deck
    assert series[0][0].startswith("Housing (Cerakote)") and series[-1][0].startswith("Housing (Ref)")
    raw, _ = sl.spectra_series(fixture_colors["OliveDrab"], sl.ChartOptions(normalized=False))
    assert max(float(y.max()) for _, _, y in raw) < 1.0
    colors, _ = deck_colors
    series, _ = sl.spectra_series(colors["Citron"], sl.ChartOptions())
    assert [n for n, _, _ in series] == ["GVX Normalized", "Band Normalized"]   # the deck's own columns


def test_accent_is_a_readable_version_of_the_color(fixture_colors, deck_colors):
    for c in fixture_colors.values():
        a = sl.accent_hex(c)
        assert len(a) == 7 and a.startswith("#")
    colors, _ = deck_colors                                          # the deck's six colors: its own ΔM colors
    assert {k: sl.card_accent(sl.display_name(k), c) for k, c in colors.items()} == {
        "CirrusBlue": "0089A8", "Citron": "A9B43E", "Coral": "E78A71", "DustRose": "CBAFB1",
        "FernGreen": "97A172", "LightPruple": "ADAAD2"}
    assert not hasattr(sl.SlideOptions(), "accent")                  # no color customization on slides


def _fake_color(name, d65, vals):
    class CD(cc.ColorData):
        @property
        def trials(self):
            return [t]
    t = cc.Trial(f"{name}_X", "Housing (X)", "X")
    t.deltas = {"D65": {"dE": d65}, **{ill: {"dE": de} for ill, (de, dm) in vals.items()}}
    t.mi = {ill: dm for ill, (de, dm) in vals.items()}
    return CD(name)


def _value_colors(prs):
    out = {}
    for sh in prs.slides[0].shapes:
        if sh.has_text_frame and sh.text_frame.text:
            r = sh.text_frame.paragraphs[0].runs[0]
            out[sh.text_frame.text] = str(r.font.color.rgb)
    return out


def test_verdict_card_uses_the_deck_colors():
    # Deck slide 54 (Citron, High Risk) and 57 (Coral, Inconclusive) with their own numbers.
    citron = _fake_color("Citron", 2.82, {"TL84": (4.61, 3.31), "CWF": (3.53, 1.46), "LEDB2": (4.89, 3.25)})
    coral = _fake_color("Coral", 5.33, {"TL84": (1.36, 4.01), "CWF": (2.44, 4.50), "LEDB2": (4.26, 5.24)})
    colors = {"Citron": citron, "Coral": coral}
    png, pptx = sl.snapshot(sl.SlideSpec("verdict", "Citron", "Citron"), colors, None, png_size=(960, 540))
    prs = Presentation(io.BytesIO(pptx))
    c = _value_colors(prs)
    assert c["2.82"] == sl.DECK_PASS == "70AD47" and c["1.46"] == sl.DECK_PASS
    assert c["4.61"] == c["3.31"] == c["3.53"] == sl.DECK_FAIL == "FF0000"
    assert c["High Risk"] == sl.DECK_FAIL and c["ΔE, TL84"] == "000000"
    assert {s.left for s in prs.slides[0].shapes if s.has_text_frame and s.text_frame.text == "Citron"} == \
        {sl.CARD_TITLE[0] + sl.VERDICT_DX}                              # the deck's group position
    pics = [sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert len(pics) == 4                                            # ✅ ❌ 👀 ❌, no chart
    _, pptx = sl.snapshot(sl.SlideSpec("verdict", "Coral", "Coral"), colors, None, png_size=(960, 540))
    prs = Presentation(io.BytesIO(pptx))
    c = _value_colors(prs)
    assert c["Inconclusive"] == sl.DECK_INCONCLUSIVE == "767171"
    assert c["5.33"] == sl.DECK_FAIL and c["4.01"] == c["4.50"] == c["5.24"] == sl.DECK_INCONCLUSIVE
    assert len([sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]) == 1   # D65 ❌ only


def test_chart_lines_use_the_samples_own_colors(fixture_colors, deck_colors):
    colors, _ = deck_colors
    citron = colors["Citron"]
    series, _ = sl.spectra_series(citron, sl.ChartOptions())
    styles = sl.sample_line_styles(citron, [n for n, _, _ in series])
    assert set(styles) == {"GVX Normalized", "Band Normalized"}
    for hexc, _ in styles.values():                                 # Citron is a yellow-green: hue kept, darkened
        L, a, b = cc._hex_lab(hexc)
        assert L <= 58.5 and b > 20 and a < 0
    olive = fixture_colors["OliveDrab"]
    series, _ = sl.spectra_series(olive, sl.ChartOptions())
    styles = sl.sample_line_styles(olive, [n for n, _, _ in series])
    assert len(styles) == len(series)
    assert len({s for s in styles.values()}) == len(styles)          # every sample distinguishable
    assert any(d for _, d in styles.values())                        # near-identical samples get a dash


def test_card_snapshot_png_and_pptx(fixture_colors, ref):
    spec = sl.SlideSpec("card", "OliveDrab", "Olive Drab", trial="OliveDrab_XE")
    png, pptx = sl.snapshot(spec, fixture_colors, ref)
    im = Image.open(io.BytesIO(png))
    assert im.size == (3840, 2160)
    assert im.getpixel((10, 10)) == (255, 255, 255)                 # white slide, not the dark app theme
    prs = Presentation(io.BytesIO(pptx))
    assert len(prs.slides) == 1
    assert (prs.slide_width, prs.slide_height) == (sl.SLIDE_W, sl.SLIDE_H)
    texts = _texts(prs)
    assert "Olive Drab" in texts and "1.31" in texts and "2.98" in texts     # ΔE D65, ΔM TL84 of the XE sample
    assert "ΔE, TL84" in texts and "ΔM" in texts
    fonts = {r.font.name for s in prs.slides for sh in s.shapes if sh.has_text_frame
             for p in sh.text_frame.paragraphs for r in p.runs}
    assert sl.FONT_HEAVY in fonts and sl.FONT_LIGHT in fonts
    pics = [sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert len(pics) == 1                                            # the small chart beside the card
    assert prs.slides[0].slide_layout.name == sl.CONTENT_LAYOUT      # deck master with the logo


def test_graph_snapshot_uses_lights(fixture_colors, ref):
    spec = sl.SlideSpec("graph", "SkyBlue", "Sky Blue", lights=("CWF", "TL84", "LEDB2"))
    png, pptx = sl.snapshot(spec, fixture_colors, ref, png_size=(1920, 1080))
    assert Image.open(io.BytesIO(png)).size == (1920, 1080)
    prs = Presentation(io.BytesIO(pptx))
    (pic,) = [sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
    assert (pic.left, pic.top, pic.width, pic.height) == sl.GRAPH_BOX
    assert Image.open(io.BytesIO(pic.image.blob)).size == sl.GRAPH_PX


def test_matrix_snapshot(fixture_colors, ref):
    spec = sl.SlideSpec("matrix", "OliveDrab", "Olive Drab")
    _, pptx = sl.snapshot(spec, fixture_colors, ref, sl.SlideOptions(show_lab=True), png_size=(960, 540))
    prs = Presentation(io.BytesIO(pptx))
    ovals = [sh for sh in prs.slides[0].shapes if sh.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE and "Oval" in sh.name]
    assert len(ovals) == 16                                          # 4 samples x 4 lights
    cols, rows = cc.color_matrix(fixture_colors["OliveDrab"])
    assert {str(o.fill.fore_color.rgb) for o in ovals} == {s.hex.lstrip("#") for _, sw in rows for s in sw.values()}


def test_render_show_with_placeholders(fixture_colors, ref):
    specs = sl.deck_plan(fixture_colors, {"Coral": "Melon"})
    assert len(specs) == 14
    r = sl.render_show(specs, fixture_colors, ref, png_size=(640, 360))
    assert len(r.pngs) == len(r.slides) == 14
    prs = Presentation(io.BytesIO(r.pptx))
    assert len(prs.slides) == 14
    texts = _texts(prs)
    assert any("isn't loaded" in t for t in texts)                  # placeholder slides say so
    assert "Melon" in texts and "Coral" not in texts                 # a stand-in keeps its own name
    with zipfile.ZipFile(io.BytesIO(r.png_zip())) as zf:
        assert len(zf.namelist()) == 14
