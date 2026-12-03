"""Deck-style slides (PNG + PPTX) in the look of the "Metamerism Index" deck. Streamlit-free.

Every slide is described once as a list of drawing primitives positioned in EMU on the deck's
26.67 x 15 in (16:9) page, then drawn by two back-ends:

* ``_draw_png``  - Pillow (text, rules, swatches) + matplotlib (the reflectance chart), so the
  PNG needs no browser, LibreOffice or PowerPoint;
* ``_draw_pptx`` - python-pptx on ``assets/deck_template.pptx`` (the deck's own master and
  "2_Content Page No Image" layout with the logo), keeping the deck's fonts, sizes, tracking and
  colors so the slide can be edited in PowerPoint.

Slide kinds, modelled on the deck:
* ``card``   - per-color summary card (deck slides 32, 35, 38, 42, 45, 49): name, ΔE at D65,
               ΔE / ΔM per supplemental light in three ruled columns, and a small chart;
* ``graph``  - full-page normalized reflectance chart with reference-lighting overlays
               (deck slides 33, 36, 39, 43, 44, 46, 47, 48);
* ``matrix`` - L*a*b* swatch grid in the style of the A/B circle slides (deck slides 24-27);
* ``placeholder`` - stands in for a deck slide whose color isn't loaded.

The deck is set in Knockout (commercial). PNGs use Oswald (SIL OFL) for Knockout and Arimo
(SIL OFL, metric-compatible with Arial) for the chart, both bundled in assets/fonts. The PPTX
keeps the Knockout font names, so it renders exactly where Knockout is installed.
"""

from __future__ import annotations

import io
import os
import re
import warnings
import difflib
import zipfile
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

import color_core as cc

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
FONT_DIR = os.path.join(ASSETS, "fonts")
TEMPLATE_PPTX = os.path.join(ASSETS, "deck_template.pptx")
LOGO_PNG = os.path.join(ASSETS, "deck_logo.png")

# ---------------------------------------------------------------------------
# Deck geometry and style (measured from data/Metamerism Index.pptx)
# ---------------------------------------------------------------------------

SLIDE_W, SLIDE_H = 24387175, 13716000          # EMU, 26.67 x 15 in
EMU_PER_PT = 12700
PNG_SIZE = (3840, 2160)
LOGO_BOX = (20729575, 12880975, 2476500, 835025)   # layout logo (black box, white wordmark)
CONTENT_LAYOUT = "2_Content Page No Image"

FONT_LIGHT = "Knockout 29 Junior Ltweight"      # numbers and labels
FONT_HEAVY = "Knockout 30 Junior Welterwt"      # color names
INK = "171717"
TITLE_INK = "000000"
RULE = "878787"
MUTED = "8C8C8C"

# Colors taken from the deck's XML (srgbClr / theme colors of theme1.xml). Not user-editable.
DECK_PASS = "70AD47"            # accent6: value within tolerance, "Low Risk"
DECK_FAIL = "FF0000"            # srgbClr FF0000: value out of tolerance, "High Risk"
DECK_MODERATE = "ED7D31"        # accent2: "Moderate Risk"
DECK_INCONCLUSIVE = "767171"    # bg2 (E7E6E6) lumMod 50%: "Inconclusive" and its greyed ΔM values
VERDICT_INK = {"low": DECK_PASS, "moderate": DECK_MODERATE, "high": DECK_FAIL,
               "inconclusive": DECK_INCONCLUSIVE, "unknown": DECK_INCONCLUSIVE}
# ΔM color on the slides 32-49 cards (srgbClr per slide). Other colors get accent_hex().
DECK_ACCENTS = {"Citron": "A9B43E", "Fern Green": "97A172", "Light Purple": "ADAAD2",
                "Cirrus Blue": "0089A8", "Coral": "E78A71", "Dust Rose": "CBAFB1"}

# Card layout (deck slide 32). Columns: TL84, CWF, LEDB2.
CARD_TITLE = (1069838, 3916740, 10057090, 1569660)
CARD_SUBTITLE = (1069838, 5330000, 10057090, 520000)
CARD_D65_VALUE = (995572, 7293462, 2621498, 1323119)
CARD_D65_LABEL = (1424456, 9022261, 1700716, 553998)
CARD_COL_VALUE_X = (3525966, 6056360, 8626964)
CARD_COL_LABEL_X = (3986810, 6517204, 8993187)
CARD_COL_LABEL_W = (1700716, 1700716, 1899371)
CARD_DE_Y, CARD_DE_LABEL_Y, CARD_DM_Y, CARD_DM_LABEL_Y = 6172200, 7533996, 8141088, 9502882
CARD_VALUE_SIZE = (2621498, 1323119)
CARD_LABEL_H = 553998
CARD_RULES_X = (3576859, 6098383, 8626247)
CARD_RULE_Y, CARD_RULE_H, CARD_RULE_W = 5943602, 4407408, 38100
CARD_BAR = (11736448, 3886589, 228570, 6476158)
CARD_CHART = (12325927, 3886589, 11379200, 6400800)
CARD_CHART_PX = (2734, 1538)

# Verdict card (deck slides 54-57): the card's number block, grouped and moved by this offset,
# with a status icon under each column and the verdict below. No chart, no bar.
VERDICT_DX, VERDICT_DY = 6071570, -1783140
VERDICT_ICON_X = (1860084, 4390477, 6920870, 9491475)      # child x of the icon boxes: D65, TL84, CWF, LEDB2
VERDICT_ICON_W = 892476
VERDICT_ICON_CY = 9455500                                   # icon centre (slide EMU), measured on the PDF
VERDICT_ICON_DX = 21500                                     # glyph centre sits slightly right of the box centre
VERDICT_ICON_SIZE = {"check": (543960, 543960), "cross": (543960, 543960), "eyes": (543960, 427548)}
VERDICT_TEXT = (7165042, 10480809, 10057090, 861774)       # 50 pt bold Knockout 30 Junior Welterwt

GRAPH_BOX = (814387, 0, 22758400, 12801600)     # full-page chart picture (deck slides 33...)
GRAPH_PX = (3840, 2160)

# Text box insets (PowerPoint defaults).
INSET_X, INSET_Y = 91440, 45720

# Chart colors: the deck's charts are plotly exports with the default palette; reference
# lights keep a fixed color across slides (D65 green, CWF red, TL84 purple, LED-B2 brown).
SERIES_COLORS = ["#1f77b4", "#ff7f0e", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf", "#aec7e8", "#ffbb78"]
LIGHT_COLORS = {"D65": "#2ca02c", "CWF": "#d62728", "TL84": "#9467bd", "LEDB2": "#8c564b"}
# plotly dash names -> matplotlib dash sequences in line widths (plotly px at width 2 / 2)
DASHES = {"dash": (4.5, 4.5), "longdash": (7.5, 3), "dashdot": (4.5, 1.5, 1.5, 1.5), "dot": (1.5, 1.5)}


# ---------------------------------------------------------------------------
# The deck's slides 32-49 (minus 34, 37, 40, 41)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class DeckSlide:
    number: int
    color: str                 # color name as written on the deck
    kind: str                  # card / graph
    lights: tuple = ()         # reference lights overlaid on a graph slide

    @property
    def description(self) -> str:
        if self.kind == "card":
            return f"{self.color} summary card (ΔE / ΔM + chart)"
        return f"{self.color} reflectance graph + {' / '.join(LIGHT_LABEL[l] for l in self.lights)}"


LIGHT_LABEL = {"D65": "D65", "CWF": "CWF", "TL84": "TL84", "LEDB2": "LED-B2"}

DECK_SLIDES = [
    DeckSlide(32, "Citron", "card"),
    DeckSlide(33, "Citron", "graph", ("D65",)),
    DeckSlide(35, "Fern Green", "card"),
    DeckSlide(36, "Fern Green", "graph", ("D65",)),
    DeckSlide(38, "Light Purple", "card"),
    DeckSlide(39, "Light Purple", "graph", ("D65",)),
    DeckSlide(42, "Cirrus Blue", "card"),
    DeckSlide(43, "Cirrus Blue", "graph", ("D65",)),
    DeckSlide(44, "Cirrus Blue", "graph", ("CWF", "TL84", "LEDB2")),
    DeckSlide(45, "Coral", "card"),
    DeckSlide(46, "Coral", "graph", ("D65",)),
    DeckSlide(47, "Coral", "graph", ("TL84",)),
    DeckSlide(48, "Coral", "graph", ("LEDB2",)),
    DeckSlide(49, "Dust Rose", "card"),
]
DECK_EXCLUDED = {
    34: "Citron graph + CWF / TL84 with the mismatch bands shaded (hand-drawn)",
    37: "Fern Green graph + CWF / TL84 / LED-B2 with the mismatch bands shaded (hand-drawn)",
    40: "Light Purple graph + CWF / TL84 with the mismatch bands shaded (hand-drawn)",
    41: "Divider: “Let’s look at 3 ‘Good’ Colors”",
}
DECK_COLORS = list(dict.fromkeys(s.color for s in DECK_SLIDES))

# Slide types offered when building a show for any loaded colors.
TEMPLATE_KINDS = {
    "Summary card": ("card", ()),
    "Verdict card": ("verdict", ()),
    "Graph + D65": ("graph", ("D65",)),
    "Graph + CWF / TL84 / LED-B2": ("graph", ("CWF", "TL84", "LEDB2")),
    "Graph + CWF": ("graph", ("CWF",)),
    "Graph + TL84": ("graph", ("TL84",)),
    "Graph + LED-B2": ("graph", ("LEDB2",)),
    "Graph (no lighting)": ("graph", ()),
    "Color matrix": ("matrix", ()),
}
DEFAULT_TEMPLATE_KINDS = ["Summary card", "Graph + D65"]


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def display_name(name: str) -> str:
    """'FernGreen' -> 'Fern Green', 'Cirrus_Blue' -> 'Cirrus Blue'."""
    s = re.sub(r"[_]+", " ", str(name)).strip()
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)
    return re.sub(r"\s+", " ", s)


def match_color(deck_name: str, loaded: list[str]) -> str | None:
    """Loaded color that stands for a deck color: exact (ignoring case / spaces), else close
    spelling (the deck's own workbook spells Light Purple 'LightPruple')."""
    keys = {_key(n): n for n in loaded}
    k = _key(deck_name)
    if k in keys:
        return keys[k]
    close = difflib.get_close_matches(k, list(keys), n=1, cutoff=0.8)
    return keys[close[0]] if close else None


def default_deck_mapping(loaded: list[str]) -> dict:
    return {d: match_color(d, loaded) for d in DECK_COLORS}


# ---------------------------------------------------------------------------
# Slide plans
# ---------------------------------------------------------------------------

@dataclass
class SlideSpec:
    kind: str                       # card / graph / matrix / placeholder
    color: str | None = None        # key into the loaded colors
    title: str = ""                 # name shown on the slide
    lights: tuple = ()
    trial: str | None = None        # Trial.name for a card (None = first / no samples)
    deck_number: int | None = None
    note: str = ""

    @property
    def caption(self) -> str:
        bits = [f"Deck {self.deck_number}"] if self.deck_number else []
        if self.kind == "placeholder":
            bits.append(f"{self.title} · not loaded")
        elif self.kind in ("card", "verdict"):
            bits.append(f"{self.title} · {self.kind}" + (f" · {self.note}" if self.note else ""))
        elif self.kind == "graph":
            lights = " / ".join(LIGHT_LABEL[l] for l in self.lights) or "no lighting"
            bits.append(f"{self.title} · graph + {lights}")
        else:
            bits.append(f"{self.title} · matrix")
        return " · ".join(bits)


def _card_specs(color: cc.ColorData, key: str, title: str, all_samples: bool, deck_number=None,
                kind: str = "card") -> list[SlideSpec]:
    trials = color.trials
    if not trials:
        return [SlideSpec(kind, key, title, deck_number=deck_number, note="no ΔE data")]
    chosen = trials if all_samples else trials[:1]
    return [SlideSpec(kind, key, title, trial=t.name, deck_number=deck_number, note=t.label) for t in chosen]


def deck_plan(colors: dict, mapping: dict | None = None, missing: str = "placeholder",
              all_samples: bool = True) -> list[SlideSpec]:
    """Slides 32-49 minus 34/37/40/41, filled from the loaded colors.

    mapping: deck color name -> loaded color key (None = not loaded). Defaults to name matching.
    missing: 'placeholder' keeps a placeholder slide for colors that aren't loaded, 'skip' drops them.
    all_samples: one summary card per sample (trial); False = only the first sample."""
    if mapping is None:
        mapping = default_deck_mapping(list(colors))
    specs = []
    for d in DECK_SLIDES:
        key = mapping.get(d.color)
        if key is None or key not in colors:
            if missing == "placeholder":
                specs.append(SlideSpec("placeholder", None, d.color, d.lights, deck_number=d.number,
                                       note=f"{d.description}: {d.color} isn't loaded"))
            continue
        title = d.color if _key(d.color) == _key(key) or match_color(d.color, [key]) else display_name(key)
        if d.kind == "card":
            specs.extend(_card_specs(colors[key], key, title, all_samples, d.number))
        else:
            specs.append(SlideSpec("graph", key, title, d.lights, deck_number=d.number))
    return specs


def template_plan(colors: dict, names: list[str], kinds: list[str], all_samples: bool = True) -> list[SlideSpec]:
    """The deck's per-color pattern applied to any loaded colors: for each color, the chosen
    slide kinds (see TEMPLATE_KINDS) in the order given."""
    specs = []
    for name in names:
        if name not in colors:
            continue
        title = display_name(name)
        for label in kinds:
            kind, lights = TEMPLATE_KINDS[label]
            if kind in ("card", "verdict"):
                specs.extend(_card_specs(colors[name], name, title, all_samples, kind=kind))
            else:
                specs.append(SlideSpec(kind, name, title, lights))
    return specs


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------

@dataclass
class ChartOptions:
    normalized: bool = True             # deck style: curves divided by their joint maximum
    columns: list | None = None         # spectral columns to plot (None = all)
    truncate_samples: bool = False      # limit sample curves to 400-700 nm
    truncate_lights: bool = False       # limit lighting curves to 400-700 nm
    x_range: tuple | None = None        # None = everything drawn
    y_range: tuple | None = None        # None = auto (deck), e.g. (0, 1)
    line_colors: dict = field(default_factory=dict)   # series / light column -> hex (overrides the default)
    line_dashes: dict = field(default_factory=dict)   # series -> plotly dash name (overrides the default)
    lab_colors: bool = True             # default sample colors: their own L*a*b* (cc.spectral_line_styles)
    light_columns: list | None = None   # explicit reference-lighting columns (overrides spec.lights)


@dataclass
class SlideOptions:
    chart: ChartOptions = field(default_factory=ChartOptions)
    show_lab: bool = False              # print L*a*b* under matrix swatches
    de_tol: float = 3.0                 # verdict card limits (the app's "Limits")
    dm_tol: float = 3.0


# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------

def _series_order(name: str) -> int:
    n = str(name).lower()
    return 2 if "ref" in n else 1 if "band" in n else 0


def spectra_series(color: cc.ColorData, opts: ChartOptions) -> tuple[list, str]:
    """[(legend name, wavelengths, values)], y-axis title. Housing samples first, then the band,
    then the reference, matching the deck's GVX / Band order."""
    df = color.spectral
    if df is None or len(df.columns) < 2:
        return [], ""
    wl = df["WL (nm)"].to_numpy(dtype=float)
    norm_cols = [c for c in df.columns if "normalized" in str(c).lower()]
    raw_cols = [c for c in df.columns if c != "WL (nm)" and c not in norm_cols]
    if opts.columns:
        wanted = set(opts.columns)
        norm_cols = [c for c in norm_cols if c in wanted or str(c).replace(" Normalized", "") in wanted]
        raw_cols = [c for c in raw_cols if c in wanted or f"{c} Normalized" in wanted]
    out = []
    if opts.normalized and norm_cols:
        for c in sorted(norm_cols, key=_series_order):
            out.append((str(c), wl, df[c].to_numpy(dtype=float)))
    elif opts.normalized:
        vals = {c: df[c].to_numpy(dtype=float) for c in raw_cols}
        peak = max((np.nanmax(v) for v in vals.values() if np.isfinite(v).any()), default=1.0) or 1.0
        for c in sorted(raw_cols, key=_series_order):
            out.append((f"{c} Normalized", wl, vals[c] / peak))
    else:
        for c in sorted(raw_cols, key=_series_order):
            out.append((str(c), wl, df[c].to_numpy(dtype=float) / 100.0))
    if opts.truncate_samples:
        out = [(n, x[(x >= 400) & (x <= 700)], y[(x >= 400) & (x <= 700)]) for n, x, y in out]
    ylabel = "Normalized Value (Color Data)" if opts.normalized else "Reflectance (Color Data)"
    return out, ylabel


def light_columns(df_ref: pd.DataFrame | None, lights: tuple) -> list[str]:
    """Reference-lighting columns for canonical light keys, in the order asked."""
    if df_ref is None:
        return []
    by_key = {}
    for c in df_ref.columns[1:]:
        k = cc.canonical_illuminant(c)
        if k and k not in by_key:
            by_key[k] = c
    return [by_key[k] for k in lights if k in by_key]


def accent_hex(color: cc.ColorData) -> str:
    """ΔM accent for a card: the color itself (as the deck does: 0089A8 Cirrus Blue, E78A71 Coral,
    CBAFB1 Dust Rose ...), with pale colors darkened and saturated so they read on white
    (the deck's Citron is A9B43E)."""
    lab = cc.standard_lab(color).get("D65") or _lab_from_spectral(color)
    if lab is None:
        return "#" + RULE
    L, a, b = lab
    C, h = float(np.hypot(a, b)), float(np.arctan2(b, a))
    if L > 72.0:                     # too pale to read on white: darken, and keep it colorful
        C = min(70.0, C * (1.0 + (L - 72.0) / 10.0))
        L = 72.0
    rgb, _ = cc.lab_to_srgb(L, C * np.cos(h), C * np.sin(h))
    return cc.rgb_hex(rgb)


def card_accent(spec_title: str, color: cc.ColorData) -> str:
    """ΔM color of a slides 32-49 card: the deck's own value for its six colors, else accent_hex()."""
    for name, hexc in DECK_ACCENTS.items():
        if _key(name) in (_key(spec_title or ""), _key(color.name)) or match_color(name, [color.name]):
            return hexc
    return accent_hex(color).lstrip("#").upper()


def _lab_from_spectral(color: cc.ColorData):
    df = color.spectral
    if df is None or len(df.columns) < 2:
        return None
    cols = [c for c in df.columns if c != "WL (nm)" and "normalized" not in str(c).lower()]
    if not cols:
        return None
    col = next((c for c in cols if "ref" in str(c).lower()), cols[0])
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import colour
            data = dict(zip(df["WL (nm)"].astype(float), df[col].astype(float) / 100.0))
            sd = colour.SpectralDistribution(data)
            cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
            ill = colour.SDS_ILLUMINANTS["D65"]
            sd = sd.copy().align(colour.SpectralShape(360, 780, 10)) if hasattr(sd, "align") else sd
            xyz = colour.sd_to_XYZ(sd, cmfs, ill) / 100.0
            wp = colour.CCS_ILLUMINANTS["CIE 1931 2 Degree Standard Observer"]["D65"]
            L, a, b = colour.XYZ_to_Lab(xyz, wp)
            return float(L), float(a), float(b)
    except Exception:
        return None


def _fmt(v) -> str:
    return "—" if v is None else f"{v:.2f}"


def find_trial(color: cc.ColorData, name: str | None):
    trials = color.trials
    if not trials:
        return None
    return next((t for t in trials if t.name == name), trials[0])


# ---------------------------------------------------------------------------
# Chart (matplotlib, styled like the deck's plotly exports)
# ---------------------------------------------------------------------------

def _font_or(preferred: str, fallback: str) -> str:
    path = os.path.join(FONT_DIR, preferred)
    return path if os.path.exists(path) else os.path.join(FONT_DIR, fallback)


_FONTS = {
    # The deck's Knockout cuts when they have been converted into assets/fonts (see README note);
    # otherwise Oswald stand-ins matched to the deck PDF by stroke thickness and ink area at 3840 px:
    # 390 for Knockout 29 Junior Ltweight (numbers, labels), 420 for Knockout 30 Junior Welterwt
    # (titles, verdict).
    "light": _font_or("Knockout-29-Junior-Ltweight.ttf", "Oswald-390.ttf"),
    "heavy": _font_or("Knockout-30-Junior-Welterwt.ttf", "Oswald-420.ttf"),
    "sans": os.path.join(FONT_DIR, "Arimo-Regular.ttf"),
    "sans_bold": os.path.join(FONT_DIR, "Arimo-Bold.ttf"),
}


def render_chart(series: list, lights: list, df_ref: pd.DataFrame | None, title: str, ylabel: str,
                 size: tuple = GRAPH_PX, layout_width: float = 1920, opts: ChartOptions | None = None,
                 styles: dict | None = None) -> Image.Image:
    """Reflectance chart in the look of the deck's plotly exports: white, light horizontal grid,
    bold title top-left, horizontal legend top-right, lighting dashed on a right-hand axis."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.font_manager import FontProperties
    from matplotlib.ticker import FuncFormatter, MaxNLocator
    from matplotlib.lines import Line2D

    opts = opts or ChartOptions()
    W, H = size
    dpi = 100
    s = W / layout_width                     # px per plotly layout px
    pt = lambda layout_px: layout_px * s * 72 / dpi   # noqa: E731
    lh = H / s                               # layout height

    fig = Figure(figsize=(W / dpi, H / dpi), dpi=dpi, facecolor="white")
    FigureCanvasAgg(fig)
    has_y2 = bool(lights)
    left, right = 72 / layout_width, 1 - (144 if has_y2 else 50) / layout_width
    top, bottom = 1 - 101 / lh, 89 / lh
    ax = fig.add_axes([left, bottom, right - left, top - bottom])
    fp = lambda size_px, bold=False: FontProperties(fname=_FONTS["sans_bold" if bold else "sans"], size=pt(size_px))  # noqa: E731
    grid, tick_c, text_c, title_c = "#E6EAF1", "#808495", "#262730", "#31333F"

    styles = styles or {}
    handles = []
    for i, (name, x, y) in enumerate(series):
        base = name.replace(" Normalized", "")
        st_c, st_d = styles.get(name) or styles.get(base) or (None, None)
        c = opts.line_colors.get(name) or opts.line_colors.get(base) or st_c or SERIES_COLORS[i % len(SERIES_COLORS)]
        dash = opts.line_dashes.get(name) or opts.line_dashes.get(base) or st_d
        kw = {"dashes": DASHES[dash]} if dash in DASHES else {"solid_joinstyle": "round"}
        (h,) = ax.plot(x, y, color=c, lw=pt(2), label=name, zorder=3, **kw)
        h._deck_dash = dash
        handles.append(h)
    ax2 = None
    if has_y2 and df_ref is not None:
        ax2 = ax.twinx()
        ax2.set_position(ax.get_position())
        xcol = df_ref.columns[0]
        sub = df_ref[(df_ref[xcol] >= 400) & (df_ref[xcol] <= 700)] if opts.truncate_lights else df_ref
        for col in lights:
            key = cc.canonical_illuminant(col)
            c = opts.line_colors.get(col) or LIGHT_COLORS.get(key, "#2ca02c")
            (h,) = ax2.plot(sub[xcol].to_numpy(float), sub[col].to_numpy(float), color=c, lw=pt(2),
                            dashes=DASHES["dash"], label=str(col), zorder=2)
            h._deck_dash = "dash"
            handles.append(h)

    fmt = FuncFormatter(lambda v, _: f"{v:.10g}" if abs(v) > 1e-12 else "0")
    for a in [ax] + ([ax2] if ax2 is not None else []):
        for sp in a.spines.values():
            sp.set_visible(False)
        a.tick_params(length=0, colors=tick_c, pad=pt(6))
        a.yaxis.set_major_locator(MaxNLocator(nbins=11, steps=[1, 2, 2.5, 5, 10]))
        a.yaxis.set_major_formatter(fmt)
        a.margins(x=0, y=0.03)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=9, steps=[1, 2, 5, 10], integer=True))
    ax.xaxis.set_major_formatter(fmt)
    ax.set_facecolor("white")
    ax.grid(axis="y", color=grid, lw=pt(1))
    ax.grid(axis="x", visible=False)
    ax.set_axisbelow(True)
    if ax2 is not None:
        ax2.grid(False)
        ax.set_zorder(ax2.get_zorder() + 1)      # sample curves above the lighting
        ax.patch.set_visible(False)
        ax2.set_facecolor("white")
        ax2.patch.set_visible(True)
    # x range: union of what's drawn
    xs = [x for _, x, _ in series if len(x)] + ([df_ref[df_ref.columns[0]].to_numpy(float)] if ax2 is not None else [])
    if xs:
        lo = min(float(np.nanmin(x)) for x in xs)
        hi = max(float(np.nanmax(x)) for x in xs)
        if ax2 is not None and opts.truncate_lights:
            hi = min(hi, max(float(np.nanmax(x)) for _, x, _ in series)) if series else hi
        ax.set_xlim(lo, hi)
    if opts.x_range is not None:
        ax.set_xlim(*opts.x_range)
    if opts.y_range is not None:
        ax.set_ylim(*opts.y_range)

    ax.set_xlabel("Wavelength (nm)", fontproperties=fp(14), color=tick_c, labelpad=pt(10))
    ax.set_ylabel(ylabel, fontproperties=fp(14), color=tick_c, labelpad=pt(10))
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_fontproperties(fp(12))
    if ax2 is not None:
        ax2.set_ylabel("Relative Power (Ref. Lighting)", fontproperties=fp(14), color=tick_c,
                       labelpad=pt(12), rotation=90)
        for lbl in ax2.get_yticklabels():
            lbl.set_fontproperties(fp(12))

    fig.text(5 / layout_width, 1 - 34 / lh, title, fontproperties=fp(16, bold=True), color=title_c,
             ha="left", va="center")
    if handles:
        leg_handles = []
        for h in handles:
            proxy = Line2D([], [], color=h.get_color(), lw=pt(2))
            dash = getattr(h, "_deck_dash", None)
            if dash in DASHES:
                proxy.set_dashes(tuple(v * 2 / 3 for v in DASHES[dash]))   # short legend sample, like plotly
            leg_handles.append(proxy)
        fig.legend(leg_handles, [h.get_label() for h in handles], loc="center right",
                   bbox_to_anchor=(1 - 38 / layout_width, 1 - 47 / lh), ncol=len(handles), frameon=False,
                   prop=fp(12), labelcolor=text_c, handlelength=2.2, handletextpad=0.5, columnspacing=0.2,
                   borderaxespad=0)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor="white")
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def chart_for(spec_color: cc.ColorData, name: str, lights_cols: list, df_ref, opts: ChartOptions,
              size=GRAPH_PX, layout_width=1920) -> Image.Image | None:
    series, ylabel = spectra_series(spec_color, opts)
    if not series:
        return None
    title = f"{'Normalized ' if opts.normalized else ''}Reflectance Data: {name}"
    styles = sample_line_styles(spec_color, [n for n, _, _ in series]) if opts.lab_colors else {}
    return render_chart(series, lights_cols, df_ref, title, ylabel, size=size, layout_width=layout_width,
                        opts=opts, styles=styles)


def sample_line_styles(color: cc.ColorData, series_names: list, background: str = "light") -> dict:
    """{series name: (hex, dash)}: each sample drawn in its own L*a*b* color, made visible on the
    background (cc.spectral_line_styles). '<col> Normalized' series use their raw column's color."""
    base = {n: str(n).replace(" Normalized", "") for n in series_names}
    cols = list(dict.fromkeys(base.values()))
    by_col = cc.spectral_line_styles(color, cols, background)
    return {n: by_col[b] for n, b in base.items() if b in by_col}


# ---------------------------------------------------------------------------
# Slide primitives (EMU)
# ---------------------------------------------------------------------------

@dataclass
class Text:
    box: tuple                  # x, y, w, h
    runs: list                  # [(text, hex color)]
    size: float                 # pt
    font: str = "light"         # light / heavy
    spc: float = 0              # tracking, pt (deck: -3 numbers, +3 labels)
    align: str = "center"       # left / center / right
    wrap: bool = True
    bold: bool = False


@dataclass
class Rule:
    x: int
    y: int
    w: int
    h: int
    width: int = CARD_RULE_W     # line weight, EMU
    color: str = RULE


@dataclass
class Rect:
    box: tuple
    fill: str


@dataclass
class Oval:
    box: tuple
    fill: str
    outline: str | None = None


@dataclass
class Picture:
    box: tuple
    image: Image.Image


@dataclass
class Slide:
    shapes: list
    caption: str = ""


def _deck_font(role: str) -> str:
    return FONT_HEAVY if role == "heavy" else FONT_LIGHT


def build_slide(spec: SlideSpec, colors: dict, df_ref, options: SlideOptions | None = None) -> Slide:
    options = options or SlideOptions()
    if spec.kind == "placeholder" or spec.color not in colors:
        return Slide(_placeholder_shapes(spec), spec.caption)
    color = colors[spec.color]
    if spec.kind == "card":
        return Slide(_card_shapes(spec, color, df_ref, options), spec.caption)
    if spec.kind == "graph":
        return Slide(_graph_shapes(spec, color, df_ref, options), spec.caption)
    if spec.kind == "matrix":
        return Slide(_matrix_shapes(spec, color, options), spec.caption)
    if spec.kind == "verdict":
        return Slide(_verdict_shapes(spec, color, options), spec.caption)
    raise ValueError(spec.kind)


def _card_shapes(spec: SlideSpec, color: cc.ColorData, df_ref, options: SlideOptions) -> list:
    accent = card_accent(spec.title, color)
    trial = find_trial(color, spec.trial)
    d65 = trial.deltas.get("D65", {}).get("dE") if trial else None
    shapes = [Text(CARD_TITLE, [(spec.title or display_name(spec.color), TITLE_INK)], 96, "heavy")]
    sub = []
    if trial is not None:
        sub.append(trial.label)
    if color.standard_name:
        sub.append(f"vs {cc.standard_row_label(color)}")
    if trial is None:
        sub.append("no ΔE / ΔM data loaded")
    if len(color.trials) > 1 or trial is None or color.standard_name:
        shapes.append(Text(CARD_SUBTITLE, [("  ".join(sub), MUTED)], 24, "light", spc=1))
    shapes.append(Text((*CARD_D65_VALUE[:2], *CARD_VALUE_SIZE), [(_fmt(d65), INK)], 79.98, spc=-3, wrap=False))
    shapes.append(Text(CARD_D65_LABEL, [("Δ", INK), ("E, D65", INK)], 30, spc=3, wrap=False))
    for i, ill in enumerate(cc.SUPPLEMENTAL):
        de = trial.deltas.get(ill, {}).get("dE") if trial else None
        dm = trial.mi.get(ill) if trial else None
        vx, lx, lw = CARD_COL_VALUE_X[i], CARD_COL_LABEL_X[i], CARD_COL_LABEL_W[i]
        shapes.append(Text((vx, CARD_DE_Y, *CARD_VALUE_SIZE), [(_fmt(de), INK)], 79.98, spc=-3, wrap=False))
        shapes.append(Text((lx, CARD_DE_LABEL_Y, lw, CARD_LABEL_H), [("Δ", INK), (f"E, {ill}", INK)], 30, spc=3, wrap=False))
        shapes.append(Text((vx, CARD_DM_Y, *CARD_VALUE_SIZE), [(_fmt(dm), accent)], 79.98, spc=-3, wrap=False))
        shapes.append(Text((lx, CARD_DM_LABEL_Y, lw, CARD_LABEL_H), [("Δ", accent), ("M", accent)], 30, spc=3, wrap=False))
        shapes.append(Rule(CARD_RULES_X[i], CARD_RULE_Y, 0, CARD_RULE_H))
    shapes.append(Rect(CARD_BAR, RULE))
    chart_opts = replace(options.chart, light_columns=None)
    chart = chart_for(color, spec.color, [], df_ref, chart_opts, size=CARD_CHART_PX, layout_width=1920)
    if chart is not None:
        shapes.append(Picture(CARD_CHART, chart))
    return shapes


_icon_cache: dict = {}


def _icon(name: str) -> Image.Image | None:
    path = os.path.join(ASSETS, f"deck_icon_{name}.png")
    if not os.path.exists(path):
        return None
    if name not in _icon_cache:
        _icon_cache[name] = Image.open(path).convert("RGBA")
    return _icon_cache[name]


def _verdict_icon(col: int, name: str) -> Picture | None:
    img = _icon(name)
    if img is None:
        return None
    w, h = VERDICT_ICON_SIZE[name]
    cx = VERDICT_ICON_X[col] + VERDICT_DX + VERDICT_ICON_W // 2 + VERDICT_ICON_DX
    return Picture((cx - w // 2, VERDICT_ICON_CY - h // 2, w, h), img)


def _verdict_shapes(spec: SlideSpec, color: cc.ColorData, options: SlideOptions) -> list:
    """Deck slides 54-57: ΔE / ΔM per light colored pass (accent6) / fail (FF0000), a status icon per
    column (D65: pass / fail; each light: low ✅, moderate 👀, high ❌) and the verdict. When ΔE at
    D65 fails the card is Inconclusive: ΔM values are greyed and only the D65 icon is shown."""
    dx, dy = VERDICT_DX, VERDICT_DY

    def at(box):
        x, y, w, h = box
        return (x + dx, y + dy, w, h)

    def ink(ok):
        return DECK_INCONCLUSIVE if ok is None else DECK_PASS if ok else DECK_FAIL

    trial = find_trial(color, spec.trial)
    ev = cc.evaluate_trial(trial, options.de_tol, options.dm_tol) if trial else None
    verdict = ev["verdict"] if ev else cc.VERDICTS["unknown"]
    inconclusive = verdict.key == "inconclusive"
    shapes = [Text(at(CARD_TITLE), [(spec.title or display_name(spec.color), TITLE_INK)], 96, "heavy")]
    if len(color.trials) > 1 and trial is not None:
        shapes.append(Text(at(CARD_SUBTITLE), [(trial.label, MUTED)], 24, "light", spc=1))
    d65 = ev["d65"] if ev else None
    shapes.append(Text(at((*CARD_D65_VALUE[:2], *CARD_VALUE_SIZE)), [(_fmt(d65), ink(ev["d65_ok"] if ev else None))],
                       79.98, spc=-3, wrap=False))
    shapes.append(Text(at(CARD_D65_LABEL), [("Δ", TITLE_INK), ("E, D65", TITLE_INK)], 30, spc=3, wrap=False))
    icons = []
    if ev and ev["d65_ok"] is not None:
        icons.append((0, "check" if ev["d65_ok"] else "cross"))
    for i, ill in enumerate(cc.SUPPLEMENTAL):
        lt = ev["lights"][ill] if ev else {"dE": None, "dM": None, "dE_ok": None, "dM_ok": None, "status": "unknown"}
        vx, lx, lw = CARD_COL_VALUE_X[i], CARD_COL_LABEL_X[i], CARD_COL_LABEL_W[i]
        dm_ink = DECK_INCONCLUSIVE if inconclusive else ink(lt["dM_ok"])
        shapes.append(Text(at((vx, CARD_DE_Y, *CARD_VALUE_SIZE)), [(_fmt(lt["dE"]), ink(lt["dE_ok"]))], 79.98, spc=-3, wrap=False))
        shapes.append(Text(at((lx, CARD_DE_LABEL_Y, lw, CARD_LABEL_H)), [("Δ", TITLE_INK), (f"E, {ill}", TITLE_INK)], 30, spc=3, wrap=False))
        shapes.append(Text(at((vx, CARD_DM_Y, *CARD_VALUE_SIZE)), [(_fmt(lt["dM"]), dm_ink)], 79.98, spc=-3, wrap=False))
        shapes.append(Text(at((lx, CARD_DM_LABEL_Y, lw, CARD_LABEL_H)), [("Δ", TITLE_INK), ("M", TITLE_INK)], 30, spc=3, wrap=False))
        x, y, w, h = at((CARD_RULES_X[i], CARD_RULE_Y, 0, CARD_RULE_H))
        shapes.append(Rule(x, y, w, h))
        if not inconclusive and lt["status"] in ("low", "moderate", "high"):
            icons.append((i + 1, {"low": "check", "moderate": "eyes", "high": "cross"}[lt["status"]]))
    for col, name in icons:
        pic = _verdict_icon(col, name)
        if pic is not None:
            shapes.append(pic)
    shapes.append(Text(VERDICT_TEXT, [(verdict.label, VERDICT_INK.get(verdict.key, DECK_INCONCLUSIVE))], 50,
                       "heavy", bold=True))
    return shapes


def _graph_shapes(spec: SlideSpec, color: cc.ColorData, df_ref, options: SlideOptions) -> list:
    lights = options.chart.light_columns if options.chart.light_columns is not None else light_columns(df_ref, spec.lights)
    chart = chart_for(color, spec.color, lights, df_ref, options.chart)
    if chart is None:
        return _placeholder_shapes(replace(spec, note=f"{spec.title}: no spectral reflectance data"))
    return [Picture(GRAPH_BOX, chart)]


def _placeholder_shapes(spec: SlideSpec) -> list:
    head = f"Slide {spec.deck_number}" if spec.deck_number else "Slide"
    return [
        Text((1069838, 5300000, 22247500, 1569660), [(spec.title, "B4B4B4")], 96, "heavy"),
        Text((1069838, 7000000, 22247500, 700000), [(f"{head} · {spec.note or 'not loaded'}", "9A9A9A")], 30, spc=1),
        Text((1069838, 7800000, 22247500, 700000),
             [("Load this color, or map another color to it, to fill this slide.", "B4B4B4")], 24, spc=1),
    ]


def _matrix_shapes(spec: SlideSpec, color: cc.ColorData, options: SlideOptions) -> list:
    """Circles in the style of deck slides 24-27: one column per sample (standard first),
    one row per light with the light's name to the right; color name and notes on the right."""
    cols, rows = cc.color_matrix(color)
    shapes = []
    info_x, info_w = 16200000, 7300000
    shapes.append(Text((info_x, 3916740, info_w, 1569660), [(spec.title or display_name(spec.color), TITLE_INK)], 80, "heavy"))
    lines = []
    if color.standard_name:
        lines.append(f"Standard: {cc.standard_row_label(color)}")
    lines.append("L*a*b* shown as exact sRGB")
    shapes.append(Text((info_x, 5500000, info_w, 1400000), [("\n".join(lines), INK)], 30, spc=1))
    if not rows:
        shapes.append(Text((1069838, 6000000, 13500000, 900000), [("No L*a*b* values loaded for this color", MUTED)], 36))
        return shapes
    n_c, n_r = len(rows), len(cols)
    grid_x0, grid_x1 = 1500000, 13700000          # circles + gaps; light labels to the right
    top, bottom = 2900000, 12500000
    lab_h = 520000 if options.show_lab else 0
    pitch_y = (bottom - top) / n_r
    pitch_x = (grid_x1 - grid_x0) / n_c
    d = int(min(3200400, pitch_y - lab_h - 300000, pitch_x * 0.86))
    col_label_size = 34 if n_c <= 4 else 26 if n_c <= 6 else 18
    for j, (label, sw) in enumerate(rows):
        cx = grid_x0 + pitch_x * (j + 0.5)
        label = label.replace("_", " ")
        if n_c > 4:   # narrow columns: 'Housing (GVX R1 T2)' -> 'GVX R1 T2'
            label = re.sub(r"^Housing \((.*)\)$", r"\1", label)
        shapes.append(Text((int(cx - pitch_x / 2), int(top - 1250000), int(pitch_x), 1150000),
                           [(label, INK)], col_label_size, "heavy"))
        for i, ill in enumerate(cols):
            cy = top + pitch_y * i + (pitch_y - lab_h) / 2
            if ill not in sw:
                shapes.append(Text((int(cx - d / 2), int(cy - 300000), d, 600000), [("—", MUTED)], 30))
                continue
            swatch = sw[ill]
            shapes.append(Oval((int(cx - d / 2), int(cy - d / 2), d, d), swatch.hex.lstrip("#"),
                               None if _lum(swatch.rgb) < 0.92 else "D9D9D9"))
            if options.show_lab:
                L, a, b = swatch.lab
                shapes.append(Text((int(cx - pitch_x / 2), int(cy + d / 2 + 40000), int(pitch_x), 460000),
                                   [(f"{L:.2f}  {a:.2f}  {b:.2f}" + ("*" if not swatch.in_gamut else ""), MUTED)], 16, spc=1))
    for i, ill in enumerate(cols):
        cy = top + pitch_y * i + (pitch_y - lab_h) / 2
        shapes.append(Text((int(grid_x1 + 150000), int(cy - 377000), 2000000, 754053),
                           [(cc.ILLUMINANT_LABELS[ill], INK)], 40, "heavy", align="left", wrap=False))
    return shapes


def _lum(rgb) -> float:
    r, g, b = (v / 255 for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# ---------------------------------------------------------------------------
# PNG back-end (Pillow)
# ---------------------------------------------------------------------------

# Oswald stands in for Knockout: scaled so cap heights match (Knockout caps are 0.70 em,
# Oswald's 0.82 em) and placed with the baseline the deck has (0.975 em below the top inset).
_OSWALD_SCALE = 0.855
_BASELINE_EM = 0.975
_font_cache: dict = {}


def _font(path: str, px: float) -> ImageFont.FreeTypeFont:
    key = (path, round(px, 1))
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(path, max(1, int(round(px))))
    return _font_cache[key]


_cmaps: dict = {}


def _cmap_has(path: str, ch: str) -> bool:
    if path not in _cmaps:
        from fontTools.ttLib import TTFont
        _cmaps[path] = set(TTFont(path).getBestCmap())
    return ord(ch) in _cmaps[path]


def _layout_line(line: str, primary: str, size_px: float, spc_px: float):
    """[(char, font, x offset)], total width. Characters the primary font lacks (Δ) fall back to Arimo."""
    out, x = [], 0.0
    scale = _OSWALD_SCALE if "Oswald" in os.path.basename(primary) else 1.0   # real Knockout: no scaling
    f_main = _font(primary, size_px * scale)
    f_fb = _font(_FONTS["sans"], size_px)
    for ch in line:
        f = f_main if _cmap_has(primary, ch) else f_fb
        out.append((ch, f, x))
        x += f.getlength(ch) + spc_px
    return out, max(0.0, x - spc_px)


def _wrap_runs(runs, primary, size_px, spc_px, max_w):
    """Splits runs into lines (explicit newlines + word wrap). Returns [[(text, color)]]."""
    lines, cur, cur_text = [], [], ""
    tokens = []
    for text, color in runs:
        for part in re.split(r"(\n| )", text):
            if part:
                tokens.append((part, color))
    for tok, color in tokens:
        if tok == "\n":
            lines.append(cur)
            cur, cur_text = [], ""
            continue
        trial_text = cur_text + tok
        _, w = _layout_line(trial_text.rstrip(), primary, size_px, spc_px)
        if max_w and w > max_w and cur_text.strip():
            lines.append(cur)
            cur, cur_text = [], ""
            if tok == " ":
                continue
        cur.append((tok, color))
        cur_text += tok
    lines.append(cur)
    return [l for l in lines] or [[]]


def _draw_text(img: Image.Image, draw: ImageDraw.ImageDraw, t: Text, k: float):
    size_px = t.size * EMU_PER_PT * k
    spc_px = t.spc * EMU_PER_PT * k
    primary = _FONTS["heavy" if t.font == "heavy" else "light"]
    x, y, w, h = t.box
    inner_x0 = (x + INSET_X) * k
    inner_w = (w - 2 * INSET_X) * k
    lines = _wrap_runs(t.runs, primary, size_px, spc_px, inner_w if t.wrap else None)
    line_h = size_px * 1.2
    baseline = (y + INSET_Y) * k + _BASELINE_EM * size_px
    for line in lines:
        text = "".join(tok for tok, _ in line).strip(" ")
        colors = []
        for tok, color in line:
            colors.extend([color] * len(tok))
        # strip the same spaces from the color list
        lead = len("".join(tok for tok, _ in line)) - len("".join(tok for tok, _ in line).lstrip(" "))
        colors = colors[lead:lead + len(text)]
        glyphs, width = _layout_line(text, primary, size_px, spc_px)
        if t.align == "center":
            x0 = inner_x0 + (inner_w - width) / 2
        elif t.align == "right":
            x0 = inner_x0 + inner_w - width
        else:
            x0 = inner_x0
        for (ch, f, dx), color in zip(glyphs, colors):
            if ch != " ":
                draw.text((x0 + dx, baseline), ch, font=f, fill="#" + color.lstrip("#"), anchor="ls")
        baseline += line_h


def _draw_oval(img: Image.Image, o: Oval, k: float):
    x, y, w, h = (v * k for v in o.box)
    ss = 4
    pad = 2
    bw, bh = int(w + 2 * pad), int(h + 2 * pad)
    mask = Image.new("L", (bw * ss, bh * ss), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([pad * ss, pad * ss, (pad + w) * ss, (pad + h) * ss], fill=255)
    mask = mask.resize((bw, bh), Image.LANCZOS)
    if o.outline:
        ring = Image.new("L", (bw * ss, bh * ss), 0)
        rd = ImageDraw.Draw(ring)
        rd.ellipse([pad * ss, pad * ss, (pad + w) * ss, (pad + h) * ss], outline=255, width=max(1, int(1.5 * ss)))
        ring = ring.resize((bw, bh), Image.LANCZOS)
        img.paste(Image.new("RGB", (bw, bh), "#" + o.outline), (int(x - pad), int(y - pad)), ring)
    fill = Image.new("RGB", (bw, bh), "#" + o.fill)
    img.paste(fill, (int(x - pad), int(y - pad)), mask)


_logo_cache: dict = {}


def _logo(w: int, h: int) -> Image.Image | None:
    if not os.path.exists(LOGO_PNG):
        return None
    if (w, h) not in _logo_cache:
        _logo_cache[(w, h)] = Image.open(LOGO_PNG).convert("RGB").resize((w, h), Image.LANCZOS)
    return _logo_cache[(w, h)]


def draw_png(slide: Slide, size: tuple = PNG_SIZE) -> Image.Image:
    W, H = size
    k = W / SLIDE_W
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    # layout: logo box (drawn under the slide's shapes, like PowerPoint)
    lx, ly, lw, lh = LOGO_BOX
    logo = _logo(int(round(lw * k)), int(round(lh * k)))
    if logo is not None:
        img.paste(logo, (int(round(lx * k)), int(round(ly * k))))
    for s in slide.shapes:
        if isinstance(s, Picture):
            x, y, w, h = s.box
            pic = s.image.resize((int(round(w * k)), int(round(h * k))), Image.LANCZOS)
            img.paste(pic, (int(round(x * k)), int(round(y * k))), pic if pic.mode == "RGBA" else None)
            # the deck's full-page charts stop above the logo; keep the logo visible
            if logo is not None and y + h > ly and x + w > lx:
                img.paste(logo, (int(round(lx * k)), int(round(ly * k))))
        elif isinstance(s, Rect):
            x, y, w, h = s.box
            draw.rectangle([x * k, y * k, (x + w) * k - 1, (y + h) * k - 1], fill="#" + s.fill)
        elif isinstance(s, Rule):
            lw_px = max(1.0, s.width * k)
            x0 = s.x * k - lw_px / 2
            draw.rectangle([x0, s.y * k, x0 + lw_px - 1, (s.y + s.h) * k], fill="#" + s.color)
        elif isinstance(s, Oval):
            _draw_oval(img, s, k)
        elif isinstance(s, Text):
            _draw_text(img, draw, s, k)
    return img


def png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False, dpi=(288, 288))
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PPTX back-end (python-pptx on the deck's master / layout)
# ---------------------------------------------------------------------------

def _new_presentation():
    from pptx import Presentation
    from pptx.util import Emu
    if os.path.exists(TEMPLATE_PPTX):
        prs = Presentation(TEMPLATE_PPTX)
        layout = next((l for l in prs.slide_layouts if l.name == CONTENT_LAYOUT), prs.slide_layouts[0])
        return prs, layout, True
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(SLIDE_W), Emu(SLIDE_H)
    layout = prs.slide_layouts[6]
    return prs, layout, False


def _pptx_text(slide, t: Text):
    from pptx.util import Emu, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_AUTO_SIZE
    from pptx.oxml.ns import qn

    x, y, w, h = t.box
    tb = slide.shapes.add_textbox(Emu(x), Emu(y), Emu(w), Emu(h))
    tf = tb.text_frame
    tf.word_wrap = t.wrap
    tf.auto_size = MSO_AUTO_SIZE.SHAPE_TO_FIT_TEXT
    align = {"center": PP_ALIGN.CENTER, "left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT}[t.align]
    # split runs on newlines into paragraphs
    paras = [[]]
    for text, color in t.runs:
        parts = text.split("\n")
        for i, part in enumerate(parts):
            if i:
                paras.append([])
            if part:
                paras[-1].append((part, color))
    for pi, runs in enumerate(paras):
        p = tf.paragraphs[0] if pi == 0 else tf.add_paragraph()
        p.alignment = align
        for text, color in runs:
            r = p.add_run()
            r.text = text
            f = r.font
            f.size = Pt(t.size)
            f.name = _deck_font(t.font)
            if t.bold:
                f.bold = True
            f.color.rgb = RGBColor.from_string(color.lstrip("#").upper())
            rpr = r._r.get_or_add_rPr()
            if t.spc:
                rpr.set("spc", str(int(round(t.spc * 100))))
            if "Δ" in text:
                rpr.set("lang", "el-GR")
            cs = rpr.makeelement(qn("a:cs"), {"typeface": "Arial"})
            rpr.append(cs)
    return tb


def _draw_pptx_slide(prs, layout, slide_def: Slide, template_logo: bool):
    from pptx.util import Emu
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR

    sl = prs.slides.add_slide(layout)
    for ph in list(sl.placeholders):
        ph._element.getparent().remove(ph._element)
    for s in slide_def.shapes:
        if isinstance(s, Picture):
            buf = io.BytesIO()
            s.image.save(buf, format="PNG")
            buf.seek(0)
            x, y, w, h = s.box
            sl.shapes.add_picture(buf, Emu(x), Emu(y), Emu(w), Emu(h))
        elif isinstance(s, Rect):
            x, y, w, h = s.box
            shp = sl.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(x), Emu(y), Emu(w), Emu(h))
            shp.fill.solid()
            shp.fill.fore_color.rgb = RGBColor.from_string(s.fill)
            shp.line.fill.background()
            shp.shadow.inherit = False
        elif isinstance(s, Rule):
            ln = sl.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Emu(s.x), Emu(s.y), Emu(s.x + s.w), Emu(s.y + s.h))
            ln.line.width = Emu(s.width)
            ln.line.color.rgb = RGBColor.from_string(s.color)
        elif isinstance(s, Oval):
            x, y, w, h = s.box
            shp = sl.shapes.add_shape(MSO_SHAPE.OVAL, Emu(x), Emu(y), Emu(w), Emu(h))
            shp.fill.solid()
            shp.fill.fore_color.rgb = RGBColor.from_string(s.fill.upper())
            if s.outline:
                shp.line.color.rgb = RGBColor.from_string(s.outline)
                shp.line.width = Emu(12700)
            else:
                shp.line.fill.background()
            shp.shadow.inherit = False
        elif isinstance(s, Text):
            _pptx_text(sl, s)
    if not template_logo and os.path.exists(LOGO_PNG):
        x, y, w, h = LOGO_BOX
        sl.shapes.add_picture(LOGO_PNG, Emu(x), Emu(y), Emu(w), Emu(h))
    return sl


def build_pptx(slides: list[Slide]) -> bytes:
    prs, layout, template_logo = _new_presentation()
    for s in slides:
        _draw_pptx_slide(prs, layout, s, template_logo)
    prs.core_properties.title = "Metamerism Index"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Public helpers
# ---------------------------------------------------------------------------

@dataclass
class Rendered:
    specs: list
    slides: list                 # [Slide]
    pngs: list                   # [bytes]
    pptx: bytes

    def png_zip(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            for i, (spec, png) in enumerate(zip(self.specs, self.pngs), 1):
                stem = re.sub(r"[^A-Za-z0-9]+", "_", spec.caption).strip("_")[:80]
                zf.writestr(f"{i:02d}_{stem}.png", png)
        return buf.getvalue()


def render_show(specs: list[SlideSpec], colors: dict, df_ref, options: SlideOptions | None = None,
                png_size: tuple = (1920, 1080), progress=None) -> Rendered:
    """Builds every slide once and draws it to PNG (preview) and into one PPTX."""
    slides, pngs = [], []
    for i, spec in enumerate(specs):
        s = build_slide(spec, colors, df_ref, options)
        slides.append(s)
        pngs.append(png_bytes(draw_png(s, png_size)))
        if progress:
            progress(i + 1, len(specs))
    return Rendered(specs, slides, pngs, build_pptx(slides))


def snapshot(spec: SlideSpec, colors: dict, df_ref, options: SlideOptions | None = None,
             png_size: tuple = PNG_SIZE) -> tuple[bytes, bytes]:
    """One slide as (PNG bytes at png_size, single-slide PPTX bytes)."""
    s = build_slide(spec, colors, df_ref, options)
    return png_bytes(draw_png(s, png_size)), build_pptx([s])
