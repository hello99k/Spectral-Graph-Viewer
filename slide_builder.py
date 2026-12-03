"""Slide layout engine: a modular Summary / Graph slide design applied to chosen colors.

Needs only slides.py and color_core.py; the Slideshow page that edits the design is slide_studio.py.

The design has two slides, each with a list of *data elements*. Only elements that appear on the
Metamerism Index deck's own graphics exist (slides 32-49 cards and graphs, 54-57 verdict cards):

Summary (deck cards / verdict cards)
  title    color name (96 pt Knockout 30), with the sample sub-title when a color has several samples
  D65 TL84 CWF LEDB2   one ruled column per light, in list order; empty until a value is added
  dE       ΔE per column over its "ΔE, <LIGHT>" label
  dM       ΔM under ΔE (deck card); never in the D65 column, which the deck shows with ΔE only
  passfail pass / fail coloring of ΔE / ΔM (verdict cards, deck 54-57)
  icons    ✅ / 👀 / ❌ per column (verdict cards)
  verdict  Low / Moderate / High Risk, Inconclusive (verdict cards)
  curves   the card's reflectance chart panel (deck cards 32-49)
Graph (deck slides 33, 36, 39, 43, 44, 46-48)
  curves   the sample reflectance curves
  D65 TL84 CWF LEDB2   reference-lighting overlays on the secondary axis

ΔE, ΔM, pass/fail, icons, verdict and title are not on the deck's graph slides, so they are refused there.

Geometry: with the chart panel the summary uses the deck card's geometry (slide 32); without it the
deck verdict card's (slide 54: the same block moved right and up, centred on the slide). Columns take
the deck's column slots in list order; fewer than four columns are centred on the four-column block.
A single value in a column sits where the deck puts the lone ΔE at D65; ΔE and ΔM together use the
deck's two rows. With the four lights in deck order the output is shape-for-shape the deck card.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import pandas as pd

import color_core as cc
import slides as sl


SUMMARY, GRAPH = "summary", "graph"
SLIDES = (SUMMARY, GRAPH)
LIGHTS = ("D65", "TL84", "CWF", "LEDB2")          # deck column order

# id -> (chip label, group, slides it may be dropped on, what it does there)
ELEMENTS = {
    "D65": ("D65", "1 · Light columns", (SUMMARY, GRAPH), "Summary: a D65 column (ΔE only, as on the deck) · Graph: D65 overlay"),
    "TL84": ("TL84", "1 · Light columns", (SUMMARY, GRAPH), "Summary: a TL84 column · Graph: TL84 overlay"),
    "CWF": ("CWF", "1 · Light columns", (SUMMARY, GRAPH), "Summary: a CWF column · Graph: CWF overlay"),
    "LEDB2": ("LED-B2", "1 · Light columns", (SUMMARY, GRAPH), "Summary: an LEDB2 column · Graph: LED-B2 overlay"),
    "dE": ("ΔE", "2 · In each column", (SUMMARY,), "ΔE in every light column"),
    "dM": ("ΔM", "2 · In each column", (SUMMARY,), "ΔM under ΔE (not at D65: the deck has no ΔM there)"),
    "icons": ("Check icons", "2 · In each column", (SUMMARY,), "Metamerism check icon per light column: ✅ low, 👀 moderate, ❌ high"),
    "passfail": ("Pass / fail colors", "2 · In each column", (SUMMARY,), "ΔE / ΔM in green or red against the limits"),
    "title": ("Color name", "Whole slide", (SUMMARY,), "The color's name as the slide title"),
    "verdict": ("Verdict", "Whole slide", (SUMMARY,), "Low / Moderate / High Risk or Inconclusive"),
    "curves": ("Reflectance curves", "Whole slide", (SUMMARY, GRAPH),
               "Summary: the card's chart panel · Graph: the sample curves"),
}
# What an element needs on the same slide before it draws anything. Until then the editor keeps it locked
# (it can't be dragged), and removing the last thing it needs removes it too (prune), so a slide never
# holds an element that does nothing.
# id -> (needs one of, why, short lock label)
NEEDS = {
    "dE": (LIGHTS, "ΔE goes in the light columns", "add a light first"),
    "dM": (("TL84", "CWF", "LEDB2"), "ΔM goes in the TL84, CWF or LED-B2 column (the deck has no ΔM at D65)",
           "add TL84, CWF or LED-B2"),
    "icons": (LIGHTS, "Check icons sit under the light columns", "add a light first"),
    "passfail": (("dE", "dM"), "Pass / fail colors the ΔE and ΔM values", "add ΔE or ΔM first"),
}


def ready(element: str, elements) -> bool:
    """Whether `element` would draw anything next to `elements`."""
    need = NEEDS.get(element)
    return need is None or any(e in elements for e in need[0])


def prune(elements) -> tuple[list, list]:
    """Drop elements whose needs aren't on the slide (repeatedly: no lights -> no ΔE -> no pass / fail).
    (kept, dropped)."""
    out, dropped = list(elements), []
    changed = True
    while changed:
        changed = False
        for e in list(out):
            if not ready(e, out):
                out.remove(e)
                dropped.append(e)
                changed = True
    return out, dropped


# The deck's own arrangements, for reference and tests.
DECK_CARD = ["title", "D65", "TL84", "CWF", "LEDB2", "dE", "dM", "curves"]
DECK_VERDICT = ["title", "D65", "TL84", "CWF", "LEDB2", "dE", "dM", "passfail", "icons", "verdict"]
DECK_GRAPH = ["curves", "D65"]

DEFAULT_CONFIG = {SUMMARY: {"enabled": True, "elements": list(DECK_CARD)},
                  GRAPH: {"enabled": True, "elements": list(DECK_GRAPH)}}


def allowed(element: str, slide: str) -> bool:
    return element in ELEMENTS and slide in ELEMENTS[element][2]


def normalize(config) -> tuple[dict, list]:
    """Clean config (known slides, known + allowed elements, no duplicates, order kept, nothing that
    would draw nothing) and the [(slide, element)] pairs that were refused."""
    out, refused = {}, []
    config = config if isinstance(config, dict) else {}
    for s in SLIDES:
        raw = config.get(s) if isinstance(config.get(s), dict) else {}
        els = []
        for e in raw.get("elements") or []:
            if not allowed(e, s):
                refused.append((s, e))
            elif e not in els:
                els.append(e)
        els, dropped = prune(els)
        refused += [(s, e) for e in dropped]
        out[s] = {"enabled": bool(raw.get("enabled", True)), "elements": els}
    return out, refused


# ---------------------------------------------------------------------------
# Layout (EMU, on the deck geometry of slides.py)
# ---------------------------------------------------------------------------

SLOT_VALUE_X = (sl.CARD_D65_VALUE[0],) + sl.CARD_COL_VALUE_X          # deck column slots, left to right
VALUE_W, VALUE_H = sl.CARD_VALUE_SIZE
SLOT_RULE_X = sl.CARD_RULES_X                                          # rule left of slots 1..3
_DECK_LABEL = {"D65": (sl.CARD_D65_LABEL[0], sl.CARD_D65_LABEL[2]),
               **{ill: (sl.CARD_COL_LABEL_X[i], sl.CARD_COL_LABEL_W[i]) for i, ill in enumerate(cc.SUPPLEMENTAL)}}
# label centre relative to the value centre, per light, as on the deck
_LABEL_OFF = {ill: _DECK_LABEL[ill][0] + _DECK_LABEL[ill][1] / 2 - (SLOT_VALUE_X[i] + VALUE_W / 2)
              for i, ill in enumerate(LIGHTS)}
SINGLE_Y, SINGLE_LABEL_Y, SINGLE_LABEL_H = sl.CARD_D65_VALUE[1], sl.CARD_D65_LABEL[1], sl.CARD_D65_LABEL[3]


def _block_shift(n: int) -> int:
    """x offset that centres n columns on the deck's four-column block."""
    if n <= 0:
        return 0
    full = SLOT_VALUE_X[3] - SLOT_VALUE_X[0]
    return int(round((full - (SLOT_VALUE_X[n - 1] - SLOT_VALUE_X[0])) / 2))


def summary_geometry(elements) -> dict:
    """Layout facts shared by the renderer and the editor's column guides."""
    lights = [e for e in elements if e in LIGHTS]
    card = "curves" in elements
    dx, dy = (0, 0) if card else (sl.VERDICT_DX, sl.VERDICT_DY)
    shift = _block_shift(len(lights))
    cols = []
    for i, ill in enumerate(lights):
        x = SLOT_VALUE_X[i] + shift + dx
        cols.append({"light": ill, "slot": i, "box": (x, sl.CARD_RULE_Y + dy, VALUE_W, sl.CARD_RULE_H)})
    return {"lights": lights, "card": card, "dx": dx, "dy": dy, "shift": shift, "columns": cols}


def _summary_raw(color: cc.ColorData, title: str, elements, options: sl.SlideOptions,
                 trial_name: str | None = None, chart_key: str | None = None, chart_scale: float = 1.0,
                 with_chart: bool = True) -> tuple[list, list]:
    """(content shapes, chart-panel shapes) at the deck's own positions, before centring."""
    els = list(elements)
    g = summary_geometry(els)
    dx, dy, shift = g["dx"], g["dy"], g["shift"]
    has = set(els).__contains__
    trial = sl.find_trial(color, trial_name)
    ev = cc.evaluate_trial(trial, options.de_tol, options.dm_tol) if trial else None
    inconclusive = bool(ev) and ev["verdict"].key == "inconclusive"
    pf = has("passfail")
    accent = sl.card_accent(title, color)

    def at(box):
        x, y, w, h = box
        return (x + dx, y + dy, w, h)

    def ink(ok):
        return sl.DECK_INCONCLUSIVE if ok is None else sl.DECK_PASS if ok else sl.DECK_FAIL

    shapes = []
    if has("title"):
        shapes.append(sl.Text(at(sl.CARD_TITLE), [(title or sl.display_name(color.name), sl.TITLE_INK)], 96, "heavy"))
        if g["card"]:      # as _card_shapes
            sub = ([trial.label] if trial is not None else []) + \
                  ([f"vs {cc.standard_row_label(color)}"] if color.standard_name else []) + \
                  (["no ΔE / ΔM data loaded"] if trial is None else [])
            if len(color.trials) > 1 or trial is None or color.standard_name:
                shapes.append(sl.Text(sl.CARD_SUBTITLE, [("  ".join(sub), sl.MUTED)], 24, "light", spc=1))
        elif len(color.trials) > 1 and trial is not None:      # as _verdict_shapes
            shapes.append(sl.Text(at(sl.CARD_SUBTITLE), [(trial.label, sl.MUTED)], 24, "light", spc=1))

    label_ink = sl.TITLE_INK if pf else sl.INK
    for col in g["columns"]:
        ill, i = col["light"], col["slot"]
        vx = SLOT_VALUE_X[i] + shift
        lw = _DECK_LABEL[ill][1]
        lx = int(round(vx + VALUE_W / 2 + _LABEL_OFF[ill] - lw / 2))
        if ill == "D65":
            de = ev["d65"] if ev else None
            de_ok = ev["d65_ok"] if ev else None
            dm = dm_ok = None
        else:
            lt = ev["lights"][ill] if ev else {}
            de, dm = lt.get("dE"), lt.get("dM")
            de_ok, dm_ok = lt.get("dE_ok"), lt.get("dM_ok")
        show_de, show_dm = has("dE"), has("dM") and ill != "D65"
        de_ink = ink(de_ok) if pf else sl.INK
        dm_ink = (sl.DECK_INCONCLUSIVE if inconclusive else ink(dm_ok)) if pf else accent
        dm_label = sl.TITLE_INK if pf else accent
        de_text = lambda y, ly, lh: [  # noqa: E731
            sl.Text(at((vx, y, VALUE_W, VALUE_H)), [(sl._fmt(de), de_ink)], 79.98, spc=-3, wrap=False),
            sl.Text(at((lx, ly, lw, lh)), [("Δ", label_ink), (f"E, {ill}", label_ink)], 30, spc=3, wrap=False)]
        dm_text = lambda y, ly, lh: [  # noqa: E731
            sl.Text(at((vx, y, VALUE_W, VALUE_H)), [(sl._fmt(dm), dm_ink)], 79.98, spc=-3, wrap=False),
            sl.Text(at((lx, ly, lw, lh)), [("Δ", dm_label), ("M", dm_label)], 30, spc=3, wrap=False)]
        if show_de and show_dm:                      # deck card: ΔE over ΔM
            shapes += de_text(sl.CARD_DE_Y, sl.CARD_DE_LABEL_Y, sl.CARD_LABEL_H)
            shapes += dm_text(sl.CARD_DM_Y, sl.CARD_DM_LABEL_Y, sl.CARD_LABEL_H)
        elif show_de:                                # one value: where the deck puts ΔE at D65
            shapes += de_text(SINGLE_Y, SINGLE_LABEL_Y, SINGLE_LABEL_H)
        elif show_dm:
            shapes += dm_text(SINGLE_Y, SINGLE_LABEL_Y, SINGLE_LABEL_H)
        if i > 0:
            shapes.append(sl.Rule(*at((SLOT_RULE_X[i - 1] + shift, sl.CARD_RULE_Y, 0, sl.CARD_RULE_H))[:4]))

    if has("icons") and ev:
        for col in g["columns"]:
            ill, i = col["light"], col["slot"]
            if ill == "D65":
                name = None if ev["d65_ok"] is None else "check" if ev["d65_ok"] else "cross"
            else:
                status = ev["lights"][ill]["status"]
                name = None if inconclusive else {"low": "check", "moderate": "eyes", "high": "cross"}.get(status)
            img = sl._icon(name) if name else None
            if img is None:
                continue
            w, h = sl.VERDICT_ICON_SIZE[name]
            cx = sl.VERDICT_ICON_X[i] + sl.VERDICT_ICON_W // 2 + sl.VERDICT_ICON_DX + shift + dx
            cy = sl.VERDICT_ICON_CY - sl.VERDICT_DY + dy
            shapes.append(sl.Picture((cx - w // 2, cy - h // 2, w, h), img))
    if has("verdict"):
        verdict = ev["verdict"] if ev else cc.VERDICTS["unknown"]
        x, y, w, h = sl.VERDICT_TEXT
        shapes.append(sl.Text((x - sl.VERDICT_DX + dx, y - sl.VERDICT_DY + dy, w, h),
                              [(verdict.label, sl.VERDICT_INK.get(verdict.key, sl.DECK_INCONCLUSIVE))], 50,
                              "heavy", bold=True))
    panel = []
    if g["card"]:
        panel.append(sl.Rect(sl.CARD_BAR, sl.RULE))
        if with_chart:
            chart = _chart(color, chart_key or color.name, (), None, replace(options.chart, light_columns=None),
                           _scaled(sl.CARD_CHART_PX, chart_scale), curves=True)
            if chart is not None:
                panel.append(sl.Picture(sl.CARD_CHART, chart))
    return shapes, panel


# ---- centring: whatever is on the card, the group sits where the deck's own full card sits ----------
# The deck's full arrangements (DECK_VERDICT without a chart panel, DECK_CARD with one) are centred: the
# verdict card on the slide, the ΔE / ΔM card in the space left of the chart panel. A partial layout is
# moved so the centre of what it draws (or, if nothing yet, its empty column outlines) lands on the centre of the deck's
# full arrangement for the same color, so the deck layouts themselves are unchanged.

_BBOX_PX = (1920, 1080)
_blank_png = None
_offset_cache: dict = {}


def _ink_box(shapes) -> tuple | None:
    """Bounding box (EMU) of what the shapes draw, measured on a render (text extents included)."""
    global _blank_png
    from PIL import ImageChops
    if _blank_png is None:
        _blank_png = sl.draw_png(sl.Slide([]), _BBOX_PX)
    if not shapes:
        return None
    b = ImageChops.difference(sl.draw_png(sl.Slide(shapes), _BBOX_PX), _blank_png).getbbox()
    if b is None:
        return None
    k = sl.SLIDE_W / _BBOX_PX[0]
    return (b[0] * k, b[1] * k, b[2] * k, b[3] * k)


def _group_box(shapes, elements) -> tuple | None:
    """What the layout draws; only when it draws nothing yet (e.g. D65 alone), its empty column outlines."""
    ink = _ink_box(shapes)
    if ink:
        return ink
    boxes = [(x, y, x + w, y + h) for x, y, w, h in (c["box"] for c in summary_geometry(elements)["columns"])]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def summary_offset(color: cc.ColorData, title: str, elements, options: sl.SlideOptions,
                   trial_name: str | None = None) -> tuple[int, int]:
    """EMU shift that centres this layout's content where the deck's full card centres its own."""
    els = tuple(elements)
    card = "curves" in els
    ck = (id(color), color.name, title, els, trial_name, repr(options))
    if ck in _offset_cache:
        return _offset_cache[ck]
    ref_els = DECK_CARD if card else DECK_VERDICT
    rk = (id(color), color.name, title, card, trial_name, repr(options))
    if rk not in _offset_cache:
        ref = _group_box(_summary_raw(color, title, ref_els, options, trial_name, with_chart=False)[0], ref_els)
        _offset_cache[rk] = ((ref[0] + ref[2]) / 2, (ref[1] + ref[3]) / 2) if ref else None
    target = _offset_cache[rk]
    own = _group_box(_summary_raw(color, title, els, options, trial_name, with_chart=False)[0], els)
    off = (0, 0)
    if target and own:
        off = (int(round(target[0] - (own[0] + own[2]) / 2)), int(round(target[1] - (own[1] + own[3]) / 2)))
        # same drawing as the deck card (one pixel of the measuring render) -> exactly the deck positions
        px = sl.SLIDE_W / _BBOX_PX[0]
        off = tuple(0 if abs(v) < px else v for v in off)
    if len(_offset_cache) > 512:
        _offset_cache.clear()
    _offset_cache[ck] = off
    return off


def _moved(shape, dx: int, dy: int):
    if dx == 0 and dy == 0:
        return shape
    if isinstance(shape, sl.Rule):
        return replace(shape, x=shape.x + dx, y=shape.y + dy)
    x, y, w, h = shape.box
    return replace(shape, box=(x + dx, y + dy, w, h))


def summary_shapes(color: cc.ColorData, title: str, elements, options: sl.SlideOptions,
                   trial_name: str | None = None, chart_key: str | None = None, chart_scale: float = 1.0) -> list:
    """The summary slide's shapes: the deck card's pieces for the chosen elements, always centred."""
    content, panel = _summary_raw(color, title, elements, options, trial_name, chart_key, chart_scale)
    dx, dy = summary_offset(color, title, elements, options, trial_name)
    return [_moved(s, dx, dy) for s in content] + panel


def graph_shapes(color: cc.ColorData, key: str, title: str, elements, df_ref, options: sl.SlideOptions,
                 chart_scale: float = 1.0) -> list:
    lights = tuple(e for e in elements if e in LIGHTS)
    curves = "curves" in elements
    if not lights and not curves:
        return []
    cols = tuple(sl.light_columns(df_ref, lights))
    chart = _chart(color, key, cols, df_ref, options.chart, _scaled(sl.GRAPH_PX, chart_scale), curves)
    if chart is None:
        return sl._placeholder_shapes(sl.SlideSpec("graph", key, title, note=f"{title}: no spectral reflectance data"))
    return [sl.Picture(sl.GRAPH_BOX, chart)]


def _scaled(px, k):
    return (max(64, int(round(px[0] * k))), max(36, int(round(px[1] * k))))


def _fp(df) -> str:
    if df is None:
        return "-"
    return str(int(pd.util.hash_pandas_object(df.astype(str), index=True).sum()))


_chart_cache: dict = {}


def _chart(color, key, light_cols, df_ref, opts, size, curves=True):
    """Chart picture, cached on its inputs (matplotlib is the slow part of a re-render)."""
    ck = (key, color.name, _fp(color.spectral), tuple(light_cols), _fp(df_ref) if light_cols else "-",
          repr(opts), size, curves)
    if ck in _chart_cache:
        return _chart_cache[ck]
    if curves:
        img = sl.chart_for(color, key, list(light_cols), df_ref, opts, size=size)
    else:
        series, ylabel = sl.spectra_series(color, opts)
        img = None
        if series and light_cols:
            name = f"{'Normalized ' if opts.normalized else ''}Reflectance Data: {key}"
            img = sl.render_chart([], list(light_cols), df_ref, name, ylabel, size=size, opts=opts)
    if len(_chart_cache) > 48:
        _chart_cache.pop(next(iter(_chart_cache)))
    _chart_cache[ck] = img
    return img


# ---------------------------------------------------------------------------
# Plans, rendering, export
# ---------------------------------------------------------------------------

@dataclass
class BuilderSpec(sl.SlideSpec):
    layout: tuple = ()               # element ids on this slide, in order

    @property
    def caption(self) -> str:
        if self.kind == GRAPH:
            lights = " / ".join(sl.LIGHT_LABEL[e] for e in self.layout if e in LIGHTS) or "no lighting"
            return f"{self.title} · graph + {lights}"
        return f"{self.title} · summary" + (f" · {self.note}" if self.note else "")


def plan(colors: dict, names: list, config: dict, all_samples: bool = True) -> list[BuilderSpec]:
    """For each chosen color: its summary slide(s) (one per sample if all_samples), then its graph
    slide. Disabled or empty slides are left out."""
    config, _ = normalize(config)
    specs = []
    for name in names:
        if name not in colors:
            continue
        title = sl.display_name(name)
        s, g = config[SUMMARY], config[GRAPH]
        if s["enabled"] and s["elements"]:
            trials = colors[name].trials
            chosen = (trials if all_samples else trials[:1]) or [None]
            for t in chosen:
                specs.append(BuilderSpec(SUMMARY, name, title, trial=t.name if t else None,
                                         note=t.label if t and len(trials) > 1 else "", layout=tuple(s["elements"])))
        if g["enabled"] and g["elements"]:
            specs.append(BuilderSpec(GRAPH, name, title, layout=tuple(g["elements"])))
    return specs


def build_slide(spec, colors: dict, df_ref, options: sl.SlideOptions | None = None,
                chart_scale: float = 1.0) -> sl.Slide:
    """A builder slide (BuilderSpec), or any slides.py SlideSpec."""
    options = options or sl.SlideOptions()
    if not isinstance(spec, BuilderSpec):
        return sl.build_slide(spec, colors, df_ref, options)
    color = colors[spec.color]
    if spec.kind == SUMMARY:
        shapes = summary_shapes(color, spec.title, spec.layout, options, spec.trial, spec.color, chart_scale)
    else:
        shapes = graph_shapes(color, spec.color, spec.title, spec.layout, df_ref, options, chart_scale)
    return sl.Slide(shapes, spec.caption)


def render_show(specs: list, colors: dict, df_ref, options: sl.SlideOptions | None = None,
                png_size: tuple = (1920, 1080), progress=None) -> sl.Rendered:
    """slides.render_show for builder specs (and plain slides.py specs, mixed)."""
    slides, pngs = [], []
    for i, spec in enumerate(specs):
        s = build_slide(spec, colors, df_ref, options)
        slides.append(s)
        pngs.append(sl.png_bytes(sl.draw_png(s, png_size)))
        if progress:
            progress(i + 1, len(specs))
    return sl.Rendered(specs, slides, pngs, sl.build_pptx(slides))


PREVIEW_SIZE = (1280, 720)
_preview_cache: dict = {}


def preview_png(spec: BuilderSpec, colors: dict, df_ref, options: sl.SlideOptions, size=PREVIEW_SIZE, fmt="PNG") -> bytes:
    """Live-preview PNG of one builder slide: the same shapes as the export, charts drawn at the
    preview resolution and cached."""
    ck = (repr(spec), _fp(colors[spec.color].spectral), _fp(colors[spec.color].deltae), id(df_ref),
          repr(options), size, fmt)
    if ck not in _preview_cache:
        k = size[0] / sl.PNG_SIZE[0]
        slide = build_slide(spec, colors, df_ref, options, chart_scale=k)
        import io
        buf = io.BytesIO()
        img = sl.draw_png(slide, size)
        if fmt == "WEBP":              # lossless: as sharp as PNG at about a third of the size
            img.save(buf, format="WEBP", lossless=True, quality=30, method=2)
        else:
            img.save(buf, format="PNG", compress_level=1)
        if len(_preview_cache) > 64:
            _preview_cache.pop(next(iter(_preview_cache)))
        _preview_cache[ck] = buf.getvalue()
    return _preview_cache[ck]


def default_options() -> sl.SlideOptions:
    """Options from the Slideshow page's chart toggles and the app's Limits."""
    import streamlit as st
    ss = st.session_state
    return sl.SlideOptions(chart=sl.ChartOptions(normalized=ss.get("show_norm", True),
                                                 truncate_samples=ss.get("show_trunc", False)),
                           de_tol=ss.get("de_tol", 3.0), dm_tol=ss.get("dm_tol", 3.0))
