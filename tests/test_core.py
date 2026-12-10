import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
DATA = os.path.join(HERE, "..", "..", "data")
FIX = os.path.join(HERE, "fixtures")

import color_core as cc  # noqa: E402


def _read(path):
    with open(path, "rb") as f:
        return f.read()


@pytest.fixture(scope="module")
def zipped():
    colors, lighting, warnings = cc.load_inputs([("colors.zip", _read(os.path.join(FIX, "colors.zip")))])
    return colors, lighting, warnings


def test_zip_loads_each_color(zipped):
    colors, lighting, warnings = zipped
    assert set(colors) == {"OliveDrab", "SkyBlue", "Melon"}
    assert lighting is None
    assert warnings == []


def test_lab_sheet(zipped):
    olive = zipped[0]["OliveDrab"]
    assert olive.standard_name == "Coloro_043-32-06"
    assert list(olive.lab.index) == ["D65", "TL84", "CWF", "LEDB2"]
    assert olive.lab.loc["TL84", "a*"] == pytest.approx(-1.63)


def test_trials_and_mi_mapping(zipped):
    trials = zipped[0]["OliveDrab"].trials
    assert [t.label for t in trials] == ["Housing (XE)", "Band", "Housing (Cerakote)"]
    xe = trials[0]
    assert xe.deltas["D65"]["dL"] == pytest.approx(0.10)
    assert xe.deltas["CWF"]["dL"] == pytest.approx(0.01)       # plain value without a letter
    assert xe.deltas["LEDB2"]["dE"] == pytest.approx(1.73)
    assert xe.mi == {"TL84": 2.98, "CWF": 1.75, "LEDB2": 1.82}


def test_fmd_sheets(zipped):
    fmd = zipped[0]["OliveDrab"].fmd
    assert set(fmd) == {"XE", "Band"}
    xe = fmd["XE"]
    assert xe.meta["Manufacturer"]                     # read from the sheet header
    assert "CAS Name" in xe.table.columns
    assert "Zinc sulfide" in set(xe.table["CAS Name"])


def test_legacy_multicolor_workbook_with_normalized_and_lighting():
    colors, lighting, _ = cc.load_inputs([("Neutrals.xlsx", _read(os.path.join(DATA, "Neutrals.xlsx")))])
    assert set(colors) == {"PowderGray", "BrightWhite", "Bone", "Black", "Cocoa"}
    assert lighting is not None and "D65" in lighting.columns
    assert "GVX Normalized" in colors["Bone"].spectral.columns
    assert colors["Bone"].lab is None and colors["Bone"].trials == []


def test_merging_same_color_from_two_files():
    files = [("a/OliveDrab.xlsx", _read(os.path.join(FIX, "OliveDrab.xlsx"))),
             ("Metamerism Final.xlsx", _read(os.path.join(DATA, "Metamerism Final.xlsx")))]
    colors, _, _ = cc.load_inputs(files)
    assert "OliveDrab" in colors and "Rust" in colors
    assert colors["OliveDrab"].lab is not None   # LAB from the new file survives the merge


def test_rounding_rule():
    assert cc.passes(3.04, 3.0) is True      # 3.04 -> 3.0
    assert cc.passes(3.05, 3.0) is False     # 3.05 -> 3.1
    assert cc.round1(2.25) == 2.3            # half-up, not banker's rounding


def test_verdicts_match_deck_examples():
    def trial(d65, lights):
        t = cc.Trial("X_A", "Housing (A)", "A")
        t.deltas["D65"] = {"dE": d65}
        for ill, (de, dm) in zip(cc.SUPPLEMENTAL, lights):
            t.deltas[ill] = {"dE": de}
            t.mi[ill] = dm
        return cc.evaluate_trial(t)["verdict"].key

    # Values from the "Metamerism Index" decks
    assert trial(3.04, [(3.37, 0.5), (3.29, 0.35), (3.33, 0.44)]) == "moderate"   # Bright White
    assert trial(1.75, [(2.34, 0.73), (1.84, 0.10), (1.40, 0.59)]) == "low"       # Bone
    assert trial(2.82, [(4.61, 3.31), (3.53, 1.46), (4.89, 3.25)]) == "high"      # Citron
    assert trial(5.33, [(1.36, 4.01), (2.44, 4.50), (4.26, 5.24)]) == "inconclusive"  # Coral
    assert trial(1.73, [(3.20, 2.01), (3.09, 1.64), (1.63, 0.70)]) == "moderate"  # Light Purple


def test_lab_to_srgb_known_values():
    assert cc.lab_to_srgb(100, 0, 0) == ((255, 255, 255), True)
    assert cc.lab_to_srgb(0, 0, 0) == ((0, 0, 0), True)
    rgb, ok = cc.lab_to_srgb(53.2408, 80.0925, 67.2032)   # sRGB red
    assert ok and rgb == (255, 0, 0)
    _, ok = cc.lab_to_srgb(50, 0, -120)                   # far outside sRGB
    assert ok is False


def test_color_matrix_rows(zipped):
    cols, rows = cc.color_matrix(zipped[0]["OliveDrab"])
    assert cols == ["D65", "TL84", "CWF", "LEDB2"]
    assert [r[0] for r in rows] == ["Coloro 043-32-06", "Housing (XE)", "Band", "Housing (Cerakote)"]
    xe_d65 = rows[1][1]["D65"].lab
    assert xe_d65 == pytest.approx((35.22, -1.08, 9.51))   # standard + (DL, Da, Db)


def test_exports_are_lossless_vector(zipped):
    cols, rows = cc.color_matrix(zipped[0]["Melon"])
    svg = cc.matrix_svg("Melon", cols, rows)
    assert svg.count("<circle") == len(rows) * len(cols)
    pdf = cc.matrix_pdf("Melon", cols, rows)
    assert pdf.startswith(b"%PDF")
    assert b"/DCTDecode" not in pdf and b"/Subtype /Image" not in pdf   # no raster images at all
    assert b"/FlateDecode" not in pdf                                     # page content uncompressed


def test_visible_line_color_keeps_hue_and_darkens_pale_colors():
    pale = cc._hex_lab(cc.visible_line_color((95.0, -2.0, 12.0)))          # a cream
    assert pale[0] == pytest.approx(58.0, abs=1.0) and pale[2] > 12.0         # darkened, still yellowish
    dark = (30.0, 10.0, 10.0)
    assert cc._hex_lab(cc.visible_line_color(dark)) == pytest.approx(dark, abs=1.0)   # dark colors stay
    assert cc._hex_lab(cc.visible_line_color(dark, "dark"))[0] == pytest.approx(60.0, abs=1.0)


def test_column_lab_and_line_styles(zipped):
    olive = zipped[0]["OliveDrab"]
    assert cc.column_lab(olive, "Housing (Ref)") == pytest.approx(cc.standard_lab(olive)["D65"])
    xe = next(t for t in olive.trials if t.material == "XE")
    assert cc.column_lab(olive, "Housing (XE)") == pytest.approx(cc.trial_lab(olive, xe)["D65"])
    cols = ["Band", "Housing (Cerakote)", "Housing (Ref)", "Housing (XE)"]
    for bg in ("light", "dark"):
        styles = cc.spectral_line_styles(olive, cols, bg)
        assert styles["Housing (Ref)"][1] is None                              # the standard: solid, true color
        assert len({h for h, _ in styles.values()}) == 4                       # all four told apart ...
        assert len({d for _, d in styles.values()}) == 4                       # ... by lightness and dash
        labs = [cc._hex_lab(h) for h, _ in styles.values()]
        assert min(np.linalg.norm(np.subtract(a, b)) for i, a in enumerate(labs) for b in labs[i + 1:]) > 5
