import os
import sys

import numpy as np
import pandas as pd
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


# ---------- Material declarations (synthetic, no workbook needed) ----------

def _fmd(label, resin=None, material=None):
    rows = [["ONCOLOR-WHITE AG02425078-ZN", "COLORANT", "1314-98-3", "Zinc sulfide"],
            [None, "ADDITIVE", "73138-45-1", "Fatty acids, montan-wax, ethylene esters"]]
    if resin:
        rows.append([None, resin, None, None])
    table = pd.DataFrame(rows, columns=["Homogenous Material", "Substance in Material", "CAS #", "CAS Name"])
    return cc.FmdSheet(material=material or label, meta={"Manufacturer": "AVIENT"}, table=table)


def _color(name, trials, fmds):
    de = pd.DataFrame({"Trial Name": [f"{name}_{t}" for t in trials], "Illuminance": ["D65"] * len(trials),
                       "DE*": [1.0] * len(trials)})
    return cc.ColorData(name=name, deltae=de, fmd={f.material: f for f in fmds})


def test_resin_family():
    assert cc.resin_family("GRIVORY GVX-5H") == "GVX"
    assert cc.resin_family("GRIVORY GVX-65H NATURAL") == "GVX"
    assert cc.resin_family("GRIVORY GV XE 11107 NAT") == "XE"
    assert cc.resin_family("XE 11107") == "XE"
    assert cc.resin_family("XE11107") == "XE"
    assert cc.resin_family("XE_GARMIN") == "XE"
    assert cc.resin_family("T2_GVX_GT11005") == "GVX"
    for none in ("Band", "Hexene", "XENON lamp", "Polyamide 6", None, float("nan"), ""):
        assert cc.resin_family(none) is None, none


def test_declared_resin_reads_the_table():
    assert cc.declared_resin(_fmd("XE", "GRIVORY GV XE 11107 NAT")) == "GRIVORY GV XE 11107 NAT"
    assert cc.declared_resin(_fmd("GVX", "GVX-65H NATURAL")) == "GVX-65H NATURAL"   # no GRIVORY: family word
    assert cc.declared_resin(_fmd("Band")) is None


def test_fmd_matches_by_label_tokens_and_family():
    c = _color("Citron", ["GVX_R1_T2", "XE11107", "Band", "Al_B2"],
               [_fmd("Band"), _fmd("GVX", "GRIVORY GVX-5H"), _fmd("XE_2", "GRIVORY GV XE 11107"),
                _fmd("XE_GARMIN", "GRIVORY GV XE 11107"), _fmd("Cerakote")])
    by = {m.key: m for m in cc.fmd_matches(c)}
    assert [t.material for t in by["GVX"].trials] == ["GVX_R1_T2"]
    assert [t.material for t in by["XE_2"].trials] == ["XE11107"]          # 'XE11107' is an XE sample
    assert [t.material for t in by["XE_GARMIN"].trials] == ["XE11107"]     # several declarations per material
    assert [t.material for t in by["Band"].trials] == ["Band"]
    assert by["Band"].matched_by == "label" and by["Band"].label_family is None
    assert by["Cerakote"].trials == [] and by["Cerakote"].matched_by is None   # listed, matched to nothing
    assert not any(m.mismatch for m in by.values())
    assert [m.key for m in cc.fmd_matches(c)] == ["GVX", "XE_2", "XE_GARMIN", "Band", "Cerakote"]  # sample order
    assert by["XE_GARMIN"].label == "XE GARMIN"


def test_fmd_labelled_xe_declaring_gvx_falls_back_to_resin():
    # Citrine: the sheet says XE, the declaration lists GVX resin, the only housing measured is GVX
    c = _color("Citrine", ["GVX", "Band"], [_fmd("XE", "GRIVORY GVX-5H")])
    (m,) = cc.fmd_matches(c)
    assert m.matched_by == "resin" and [t.material for t in m.trials] == ["GVX"]
    assert m.mismatch and m.notice == "Labelled XE, but the declaration lists GRIVORY GVX-5H"


def test_fmd_label_wins_over_disagreeing_resin():
    # DuskBlue: FMD_GVX declares an XE resin; the GVX samples are still the ones it is filed under
    c = _color("DuskBlue", ["GVX_R1_T2", "GVX_R3_T5", "Al_A2"], [_fmd("GVX", "GRIVORY GV XE 11107 NAT")])
    (m,) = cc.fmd_matches(c)
    assert m.matched_by == "label" and [t.material for t in m.trials] == ["GVX_R1_T2", "GVX_R3_T5"]
    assert m.resin_family == "XE" and m.label_family == "GVX"
    assert m.notice == "Labelled GVX, but the declaration lists GRIVORY GV XE 11107 NAT"


def test_fmd_without_samples_or_resin():
    (m,) = cc.fmd_matches(cc.ColorData(name="Lone", fmd={"XE": _fmd("XE", "GRIVORY GV XE 11107")}))
    assert m.trials == [] and m.matched_by is None and not m.mismatch
    assert cc.fmd_matches(cc.ColorData(name="Empty")) == []


def test_fmd_table_keeps_informative_columns():
    table = pd.DataFrame([
        ["ONCOLOR-WHITE AG02425078-ZN", None, "COLORANT", 7.491, None, "1314-98-3", "Zinc sulfide", "N"],
        [None, None, "POLYAMIDE", 7.339, None, None, None, "N"],
        [None, None, "GRIVORY GV XE 11107 NAT", 85, None, "n/a", "n/a", "N"],
        [None, None, "ADDITIVE", 0.0004, None, "73138-45-1", "Fatty acids", "N"],
    ], columns=["Homogenous Material", "Weight (mg)", "Substance in Material", "% Average Weight of Material",
                "Min % Average Weight of Material", "CAS #", "CAS Name", "Is it recycled material?"])
    t = cc.fmd_table(cc.FmdSheet("XE", {}, table), "GRIVORY GV XE 11107 NAT")
    assert t.product == "ONCOLOR-WHITE AG02425078-ZN"                   # single material: lifted out of the table
    assert t.columns == ["Substance", "CAS no.", "Chemical name", "Weight %"]   # empty / all-'N' columns dropped
    assert t.kinds == ["text", "cas", "text", "num"]
    assert t.rows[2] == ["GRIVORY GV XE 11107 NAT", "", "", "85"]       # 'n/a' blanked, 85.0 -> '85'
    assert t.rows[3][3] == "<0.001"
    assert t.resin_rows == [False, False, True, False]
    assert t.total == "99.8"


def test_fmd_table_ranges_and_several_materials():
    table = pd.DataFrame([["A", "PIGMENT", "1314-98-3", "Zinc sulfide", "2-3"],
                          ["B", "CARRIER", "25038-54-4", "Polyamide 6", "<0.1"]],
                         columns=["Product Name", "Chemical Type", "CAS #", "CAS Name", "%(Approx.)"])
    t = cc.fmd_table(cc.FmdSheet("GVX", {}, table))
    assert t.product == "A" and t.columns[0] == "Material"              # several materials: kept as a column
    assert t.columns[-1] == "Approx. %" and t.total is None             # ranges are not summed


def test_fmd_facts_skip_blanks_and_repeats():
    meta = {"Manufacturer": "AVIENT", "IPN": "140-AG1", "MPN": "AG1", "Description": "140-AG1",
            "Part Mass (mg)": None, "User Defined 1": "n/a"}
    assert cc.fmd_facts(cc.FmdSheet("XE", meta, pd.DataFrame())) == [("Manufacturer", "AVIENT"), ("MPN", "AG1"), ("IPN", "140-AG1")]
    assert cc.fmd_facts(cc.FmdSheet("XE", {"Description": "MB-1"}, pd.DataFrame()), product="MB-1") == []


# ---------- Spectral columns <-> ΔE trials (synthetic) ----------

_DUSK_COLS = ["Housing (A2 (A) Al)", "Housing (B1 Al)", "Housing (Coloro)", "Housing (R1 T2 XE)",
              "Housing (R1 T4 (R) XE)", "Housing (R3 T2 XE)", "Housing (R3 T3 (A) XE)"]


def _dusk(resin_in_names="GVX", fmds=()):
    """A DuskBlue-like color: curves named '<id> XE', ΔE trials '<color>_<resin>_<id>' whose resin may be
    stale, single-letter suffixes on one side only, and the standard's curve named after its library."""
    names = [f"{resin_in_names}_R1_T2", f"{resin_in_names}_R1_T4_R", f"{resin_in_names}_R3_T2_R",
             f"{resin_in_names}_R3_T3_A", "Al_B1", "Al_A2"]
    rows = []
    for i, n in enumerate(names):
        for ill in ("D65", "TL84-10", "F02-10 (CWF)", "LEDB2-10"):
            rows.append({"Trial Name": f"DuskBlue_{n}" if ill == "D65" else None, "Illuminance": ill,
                         "DL*": -float(i + 1), "Da*": 0.5, "Db*": -0.5, "DE*": 1.0})
    wl = np.arange(400, 710, 10)
    spectral = pd.DataFrame({"WL (nm)": wl, **{c: np.linspace(5, 30, len(wl)) + k for k, c in enumerate(_DUSK_COLS)}})
    lab = pd.DataFrame({"L*": [43.4], "a*": [-1.01], "b*": [-17.03]}, index=["D65"])
    return cc.ColorData(name="DuskBlue", spectral=spectral, standard_name="Coloro_122-40-14", lab=lab,
                        deltae=pd.DataFrame(rows), fmd={f.material: f for f in fmds})


@pytest.mark.parametrize("resin", ["GVX", "XE"])     # stale iColor names, and the extractor's renamed ones
def test_spectral_pairs_every_trial_with_its_curve(resin):
    c = _dusk(resin)
    pairs = {col: t.material for col, t in cc.spectral_pairs(c).items()}
    assert pairs == {
        "Housing (R1 T2 XE)": f"{resin}_R1_T2",
        "Housing (R1 T4 (R) XE)": f"{resin}_R1_T4_R",
        "Housing (R3 T2 XE)": f"{resin}_R3_T2_R",         # '_R' only in the trial name
        "Housing (R3 T3 (A) XE)": f"{resin}_R3_T3_A",
        "Housing (B1 Al)": "Al_B1",
        "Housing (A2 (A) Al)": "Al_A2",                    # '(A)' only in the curve name
    }
    assert cc.is_reference_column(c, "Housing (Coloro)")   # named after the standard (Coloro_122-40-14)
    assert not cc.is_reference_column(c, "Housing (R1 T2 XE)")
    assert not cc.is_reference_column(cc.ColorData(name="X"), "Housing (Coloro)")   # no standard name: unknown


def test_spectral_pairs_never_guesses_between_candidates():
    c = _dusk("GVX")
    c.spectral["Housing (R1 XE)"] = c.spectral["Housing (R1 T2 XE)"]   # {r1} is inside two trials' names
    pairs = cc.spectral_pairs(c)
    assert "Housing (R1 XE)" not in pairs
    assert pairs["Housing (R1 T2 XE)"].material == "GVX_R1_T2"


def test_column_lab_uses_the_paired_trial_and_the_named_standard():
    c = _dusk("GVX")
    t = next(t for t in c.trials if t.material == "GVX_R3_T2_R")
    assert cc.column_lab(c, "Housing (R3 T2 XE)") == pytest.approx(cc.trial_lab(c, t)["D65"])
    assert cc.column_lab(c, "Housing (Coloro)") == pytest.approx((43.4, -1.01, -17.03))
    styles = cc.spectral_line_styles(c, _DUSK_COLS)
    assert styles["Housing (Coloro)"] == (cc.rgb_hex(cc.lab_to_srgb(43.4, -1.01, -17.03)[0]), None)  # standard: true color


@pytest.mark.parametrize("resin, by", [("GVX", "column"), ("XE", "label")])
def test_fmd_follows_the_curve_names_when_trial_names_are_stale(resin, by):
    c = _dusk(resin, [_fmd("XE", "GRIVORY GV XE 11107 NAT")])
    (m,) = cc.fmd_matches(c)
    assert m.matched_by == by
    assert [t.material for t in m.trials] == [f"{resin}_R1_T2", f"{resin}_R1_T4_R", f"{resin}_R3_T2_R", f"{resin}_R3_T3_A"]
    assert not m.mismatch and m.notice is None               # label and declared resin agree: no CHECK LABEL


def test_fmd_trial_names_still_win_over_curve_names():
    # A GVX declaration on a color whose trials say GVX: matched by the trial names, curves not consulted
    c = _dusk("GVX", [_fmd("GVX", "GRIVORY GVX-5H"), _fmd("XE", "GRIVORY GV XE 11107 NAT")])
    by = {m.key: m for m in cc.fmd_matches(c)}
    assert by["GVX"].matched_by == "label" and len(by["GVX"].trials) == 4
    assert by["XE"].matched_by == "column" and len(by["XE"].trials) == 4


# ---------- The extractor's real output (local only; skipped when absent) ----------

E2E = os.environ.get("COLOR_E2E_DATA", os.path.join(FIX, "e2e"))
FMD_COLORS = {"BrightWhite": "XE", "Citrine": "GVX", "Citron": "GVX", "DuskBlue": "XE", "FernGreen": "GVX",
              "MineralWhite": "XE", "OliveDrab": "XE", "PastelPink": "XE", "RoseMauve": "GVX", "Rust": "XE"}


@pytest.fixture(scope="module")
def e2e():
    if not os.path.isdir(E2E):
        pytest.skip("extractor output workbooks not available (set COLOR_E2E_DATA)")
    files = [(n, _read(os.path.join(E2E, n))) for n in sorted(os.listdir(E2E)) if n.endswith(".xlsx")]
    colors, _, warnings = cc.load_inputs(files)
    assert warnings == []
    return colors


def test_e2e_every_trial_pairs_with_a_curve(e2e):
    for name, c in e2e.items():
        assert c.spectral is not None, name
        trials = c.trials
        pairs = cc.spectral_pairs(c, trials)
        assert len(pairs) == len(trials), (name, [t.name for t in trials if t not in pairs.values()])


def test_e2e_declarations_attach_without_false_notices(e2e):
    for name, fam in FMD_COLORS.items():
        c = e2e[name]
        ms = cc.fmd_matches(c)
        assert [m.key for m in ms] == [fam], name
        (m,) = ms
        assert m.trials and not m.mismatch, (name, m.matched_by, m.notice)
        for t in m.trials:      # every matched sample is that resin by its trial name or by its curve name
            col = next(col for col, p in cc.spectral_pairs(c).items() if p.name == t.name)
            assert fam in (cc.resin_family(t.material), cc.resin_family(col)), (name, t.name, col)
    dusk = e2e["DuskBlue"]
    (m,) = cc.fmd_matches(dusk)
    assert len(m.trials) == 8 and all("_R" in t.name for t in m.trials)   # the R1-R3 XE trials, not the Al ones


def test_hover_name_drops_the_housing_wrapper():
    assert cc.hover_name("Housing (A2 (A) Al)") == "A2 (A) Al"
    assert cc.hover_name("Housing (Coloro)") == "Coloro"
    assert cc.hover_name("Housing (R1 T4 (R) XE) Normalized") == "R1 T4 (R) XE normalized"
    assert cc.hover_name("Band") == "Band"
    assert cc.hover_name("Housing <x>") == "Housing &lt;x&gt;"
