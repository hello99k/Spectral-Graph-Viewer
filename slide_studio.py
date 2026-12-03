"""The Slideshow page: a visual slide builder.

The deck is a list of slide designs, repeated for every chosen color. A design is one of two kinds:

  card   a sample's numbers (ΔE / ΔM columns, icons, verdict, ...), for a set of samples:
           samples None    every sample (the default: one design, linked across all sample cards)
           samples [k...]  only those samples (1-based positions); rest=True also every sample after the
                           last one listed, so a color with more samples than the cards cover gets them all
         a card covering several samples is "linked": its slides share one design and sit together
  graph  the color's reflectance chart, every sample on it: once per color

The editor (slide_studio_frontend/) looks like PowerPoint: the real slides of one color in a list on
the left (each sample's card its own slide), the selected slide big in the middle, what is on it on the
right, "New slide" with a gallery of real renders. Previews are rendered here (slide_builder.py draws
the slides). Below it: Build, then download PowerPoint / PNGs.
"""
import base64
import html
import os

import streamlit as st

import slides as sl
import slide_builder as sb
from slide_builder import GRAPH, LIGHTS, SUMMARY

HERE = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.join(HERE, "slide_studio_frontend")
CARD = SUMMARY                     # engine names: a card is a summary slide, a graph a graph slide
KINDS = (CARD, GRAPH)

ORDER = {CARD: ["title", "D65", "TL84", "CWF", "LEDB2", "dE", "dM", "passfail", "icons", "verdict", "curves"],
         GRAPH: ["curves", "D65", "TL84", "CWF", "LEDB2"]}
LABEL = {"D65": "D65", "TL84": "TL84", "CWF": "CWF", "LEDB2": "LED-B2", "dE": "ΔE", "dM": "ΔM",
         "icons": "Check icons", "passfail": "Pass / fail colors", "title": "Color name", "verdict": "Verdict",
         "curves": "Chart"}
GRAPH_LABEL = {"curves": "Sample curves"}
# what the editor shows for each kind: (group, [elements])
GROUPS = {CARD: [("Light columns", list(LIGHTS)), ("In each column", ["dE", "dM", "icons", "passfail"]),
                 ("Also", ["title", "verdict", "curves"])],
          GRAPH: [("Curves", ["curves"]), ("Light overlays", list(LIGHTS))]}
HELP = {CARD: {"D65": "A D65 column (ΔE only: the deck has no ΔM at D65)", "TL84": "A TL84 column",
               "CWF": "A CWF column", "LEDB2": "An LED-B2 column", "dE": "ΔE in every light column",
               "dM": "ΔM under ΔE (TL84, CWF and LED-B2 columns)",
               "icons": "✅ low · 👀 moderate · ❌ high risk under each column",
               "passfail": "ΔE / ΔM in green within the limits, red over them",
               "title": "The color's name at the top", "verdict": "Low / Moderate / High Risk or Inconclusive",
               "curves": "The reflectance chart beside the numbers"},
        GRAPH: {"curves": "Every sample's reflectance curve, with the standard",
                **{k: f"The {LABEL[k]} light spectrum behind the curves" for k in LIGHTS}}}
# the gallery: (id, kind, label, elements)
LOOKS = [("deck_card", CARD, "Values + chart", sb.DECK_CARD),
         ("deck_verdict", CARD, "Verdict card", sb.DECK_VERDICT),
         ("values", CARD, "Values only", ["D65", "TL84", "CWF", "LEDB2", "dE", "dM"]),
         ("deck_graph", GRAPH, "Graph · D65", sb.DECK_GRAPH),
         ("graph_lights", GRAPH, "Graph · all lights", ["curves"] + list(LIGHTS)),
         ("graph_plain", GRAPH, "Graph · curves only", ["curves"])]
DEFAULT_SEQ = [{"id": "d1", "kind": CARD, "elements": list(sb.DECK_CARD), "samples": None, "rest": False},
               {"id": "d2", "kind": GRAPH, "elements": list(sb.DECK_GRAPH), "samples": None, "rest": False}]
PREVIEW = (1920, 1080)            # sharp on high-DPI screens
GALLERY = (960, 540)
THUMB = (960, 540)


def ordered(kind: str, elements) -> list:
    return [e for e in ORDER[kind] if e in elements]


def clean_seq(seq) -> list:
    """Known kinds, allowed elements in deck order, nothing that draws nothing, unique ids."""
    out, ids = [], set()
    for i, d in enumerate(seq if isinstance(seq, list) else []):
        if not isinstance(d, dict) or d.get("kind") not in KINDS:
            continue
        kind = d["kind"]
        els = ordered(kind, [e for e in d.get("elements") or [] if sb.allowed(e, kind)])
        els = ordered(kind, sb.prune(els)[0])
        did = str(d.get("id") or f"d{i + 1}")
        while did in ids:
            did += "x"
        ids.add(did)
        raw = d.get("samples", [d["sample"]] if isinstance(d.get("sample"), int) else None)
        samples = None
        if kind == CARD and isinstance(raw, list):
            samples = sorted({k for k in raw if isinstance(k, int) and not isinstance(k, bool) and k >= 1}) or None
        rest = bool(d.get("rest")) and samples is not None
        if samples is not None and rest and samples == list(range(1, len(samples) + 1)):
            samples, rest = None, False                 # 1..m and everything after: that is every sample
        out.append({"id": did, "kind": kind, "elements": els, "samples": samples, "rest": rest})
    return out


def expand(seq: list, n_samples: int) -> list:
    """The slides one color gets: [(design, sample index 0-based or None for a graph)], in deck order."""
    out = []
    for d in seq:
        if d["kind"] != CARD:
            out.append((d, None))
        elif d.get("samples") is None:
            out += [(d, j) for j in range(n_samples)]
        else:
            js = [k - 1 for k in d["samples"] if k <= n_samples]
            if d.get("rest"):
                js += list(range(max(d["samples"]), n_samples))
            out += [(d, j) for j in js]
    return out


def samples_of(color) -> list:
    """(trial name or None, label) for each card a color gets."""
    return [(t.name, t.label) for t in color.trials] or [(None, "")]


def plan(colors: dict, names: list, seq: list) -> list:
    """The deck: for each chosen color, every design in order; a card once per sample, a graph once."""
    specs = []
    for name in names:
        if name not in colors:
            continue
        title = sl.display_name(name)
        many = len(colors[name].trials) > 1
        samples = samples_of(colors[name])
        for d, j in expand(seq, len(samples)):
            if not d["elements"]:
                continue
            if d["kind"] == CARD:
                trial, label = samples[j]
                specs.append(sb.BuilderSpec(CARD, name, title, trial=trial, note=label if many else "",
                                            layout=tuple(d["elements"])))
            else:
                specs.append(sb.BuilderSpec(GRAPH, name, title, layout=tuple(d["elements"])))
    return specs


def _url(img: bytes) -> str:
    return "data:image/webp;base64," + base64.b64encode(img).decode("ascii")


_url_cache: dict = {}


def _preview(spec, colors, df_ref, options, size) -> str:
    k = (repr(spec), id(colors[spec.color]), size, repr(options))
    if k not in _url_cache:
        if len(_url_cache) > 400:
            _url_cache.pop(next(iter(_url_cache)))
        _url_cache[k] = _url(sb.preview_png(spec, colors, df_ref, options, size=size, fmt="WEBP"))
    return _url_cache[k]


def design_sig(d) -> str:
    return d["kind"] + ":" + ",".join(d["elements"])


def previews_for(seq: list, colors: dict, name: str, df_ref, options) -> dict:
    """{design sig: [{label, url}]}: what each design looks like for this color (one per sample for a card)."""
    color, title = colors[name], sl.display_name(name)
    out = {}
    for d in seq:
        sig = design_sig(d)
        if sig in out:
            continue
        if not d["elements"]:
            out[sig] = []
        elif d["kind"] == CARD:
            out[sig] = [{"label": label, "url": _preview(sb.BuilderSpec(CARD, name, title, trial=trial,
                                                                         layout=tuple(d["elements"])),
                                                          colors, df_ref, options, PREVIEW)}
                        for trial, label in samples_of(color)]
        else:
            out[sig] = [{"label": "", "url": _preview(sb.BuilderSpec(GRAPH, name, title, layout=tuple(d["elements"])),
                                                      colors, df_ref, options, PREVIEW)}]
    return out


def gallery_for(colors: dict, name: str, df_ref, options) -> list:
    color, title = colors[name], sl.display_name(name)
    trial = samples_of(color)[0][0]
    return [{"id": gid, "kind": kind, "label": label, "elements": ordered(kind, els),
             "url": _preview(sb.BuilderSpec(kind, name, title, trial=trial if kind == CARD else None,
                                            layout=tuple(ordered(kind, els))), colors, df_ref, options, GALLERY)}
            for gid, kind, label, els in LOOKS]


def element_info() -> dict:
    info = {}
    for kind in KINDS:
        info[kind] = [{"group": g, "items": [{"id": e, "label": GRAPH_LABEL.get(e, LABEL[e]) if kind == GRAPH else LABEL[e],
                                               "help": HELP[kind][e],
                                               "needs": ({"any": list(sb.NEEDS[e][0]), "why": sb.NEEDS[e][1]}
                                                         if e in sb.NEEDS and kind == CARD else None)}
                                              for e in els]}
                      for g, els in GROUPS[kind]]
    return info


# ---------------------------------------------------------------------------
# page
# ---------------------------------------------------------------------------

_component = None


def _editor():
    global _component
    if _component is None:
        import streamlit.components.v1 as components
        _component = components.declare_component("slide_studio", path=FRONTEND)
    return _component


def _heading(num: int, title: str, sub: str = ""):
    st.markdown(f'<div class="ssx-gap{" first" if num == 1 else ""}"></div>'
                f'<div class="ssx-step"><span class="ssx-num">{num:02d}/</span><span class="ssx-title">{html.escape(title)}</span>'
                f'<span class="ssx-sub">{html.escape(sub)}</span></div>', unsafe_allow_html=True)


CSS = """
<style>
/* the Slideshow page, after the reference sites: no rules, space between sections, 01/ labels, pill buttons */
.ssx-gap { height: 64px; }
.ssx-gap.first { height: 4px; }
.st-key-ssx_page [data-testid="stMultiSelect"] [role="group"]:has(> [data-testid="stMultiSelectTagsContainer"]) {
    border: none !important; background: transparent !important; border-radius: 0 !important; box-shadow: none !important; padding-left: 0 !important;
    height: auto !important; max-height: none !important; overflow: visible !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] > div[data-rac] { height: auto !important; max-height: none !important; overflow: visible !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] [data-tag] { border-radius: 999px !important; padding: 0 8px 0 14px !important; height: 32px !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] [data-tag] span { font-size: 14px !important; }
.st-key-ssx_page [data-testid="stMultiSelectTagsContainer"], .st-key-ssx_page [data-testid="stMultiSelectTagsContainer"] > span {
    flex-wrap: wrap !important; overflow: visible !important; max-height: none !important; height: auto !important;
    gap: 8px 6px !important; align-items: center !important; padding: 0 !important; margin: 0 !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] [data-tag] { margin: 0 !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] [role="group"]:has(> [data-testid="stMultiSelectTagsContainer"]) { padding: 0 !important; min-height: 32px !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] input {
    min-width: 180px !important; height: 32px !important; border-radius: 999px !important; background-color: #fff !important;
    background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%22140%22%20height%3D%2216%22%3E%3Ccircle%20cx%3D%227%22%20cy%3D%227%22%20r%3D%224.6%22%20fill%3D%22none%22%20stroke%3D%22%23111%22%20stroke-width%3D%221.5%22/%3E%3Cpath%20d%3D%22M10.4%2010.4%2014%2014%22%20stroke%3D%22%23111%22%20stroke-width%3D%221.5%22%20stroke-linecap%3D%22round%22/%3E%3Ctext%20x%3D%2222%22%20y%3D%2212.2%22%20font-family%3D%22Helvetica%20Neue%2C%20Arial%2C%20sans-serif%22%20font-size%3D%2211%22%20letter-spacing%3D%220.7%22%20fill%3D%22%236b6b6b%22%3ESEARCH%20COLORS%3C/text%3E%3C/svg%3E") !important; background-repeat: no-repeat !important; background-position: 12px center !important;
    padding: 0 14px 0 34px !important; margin: 0 !important; flex: 0 0 auto !important; order: -1; width: 220px !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] input:focus, .st-key-ssx_page [data-testid="stMultiSelect"] input:not([value=""]) {
    background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20width%3D%22140%22%20height%3D%2216%22%3E%3Ccircle%20cx%3D%227%22%20cy%3D%227%22%20r%3D%224.6%22%20fill%3D%22none%22%20stroke%3D%22%23111%22%20stroke-width%3D%221.5%22/%3E%3Cpath%20d%3D%22M10.4%2010.4%2014%2014%22%20stroke%3D%22%23111%22%20stroke-width%3D%221.5%22%20stroke-linecap%3D%22round%22/%3E%3C/svg%3E") !important; outline: 1px solid var(--ink) !important; outline-offset: 0 !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] [role="group"] > button { display: none !important; }
.st-key-ssx_page [data-testid="stMultiSelect"] input::placeholder { color: var(--muted) !important; font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; }
.ssx-step { display: flex; align-items: baseline; gap: 14px; flex-wrap: wrap; margin-bottom: 14px; }
.ssx-num { font-size: 12px; letter-spacing: 0.06em; color: var(--muted); }
.ssx-title { font-size: 24px; }
.ssx-sub { font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); }
.ssx-row { font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); margin: 44px 0 14px; }
/* buttons follow the app-wide pill rules in Graph.py */
/* the editor reports its height only after it loads: reserve about that much so nothing below jumps.
   Same maths as its grid: page width - slide list - panel - gaps = slide width, at 16:9, plus the top row. */
.st-key-ssx_editor_box { min-height: max(300px, calc((100vw - 2 * clamp(32px, 2.78vw, 52px) - clamp(200px, 14vw, 260px)
    - clamp(270px, 18vw, 330px) - 2 * clamp(36px, 3vw, 56px)) * 0.5625 + 120px)); }
.st-key-ssx_editor_box [data-testid=stSkeleton] { visibility: hidden; }
@media (max-width: 980px) { .st-key-ssx_editor_box { min-height: 0; } }
.st-key-ssx_links .stButton button[kind="tertiary"] { height: 32px !important; display: flex !important; align-items: center !important; }
.st-key-ssx_bottom { margin-top: 40px; }
/* toggles (24px) sit on the centre line of the 48px build / download button beside them */
.st-key-ssx_chart_row { flex: 1 1 0 !important; width: auto !important; min-width: 0; padding-top: 12px; }
/* same width and column as the slide panel above it, set apart from the panel's own controls */
div:has(> .st-key-ssx_actions) { flex: 0 0 clamp(270px, 18vw, 330px) !important; width: clamp(270px, 18vw, 330px) !important;
    margin: 0 0 0 auto !important; height: auto !important; }
.st-key-ssx_actions { flex: none !important; width: 100% !important; height: auto !important; }
.st-key-ssx_actions .stButton button[kind="tertiary"] { height: 32px !important; display: flex !important; align-items: center !important; }
.st-key-ssx_actions .stButton button[kind="primary"], .st-key-ssx_actions .stDownloadButton button { min-height: 48px !important; }
@media (max-width: 980px) { .st-key-ssx_bottom { flex-wrap: wrap !important; }
    div:has(> .st-key-ssx_actions) { flex: 1 1 100% !important; width: 100% !important; } }
.ssx-note { font-size: 12px; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); }
.st-key-ssx_page [data-testid="stImage"] img { box-shadow: 0 1px 3px rgba(17,17,17,0.08); }
.st-key-ssx_page [data-testid="stCaptionContainer"] p { font-size: 11px !important; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted) !important; }
</style>
"""


def _on_names():
    st.session_state.ssx_names = list(st.session_state.ssx_names_w)


def _set_names(names):
    st.session_state.ssx_names = list(names)


def _on_chart(k):
    st.session_state.ssx_chart[k] = bool(st.session_state[k])


def studio(colors: dict, df_ref, color_names: list, selected_color: str, fingerprint) -> None:
    """Draws the whole Slideshow page. fingerprint(names) -> str: a signature of the data those colors use."""
    with st.container(key="ssx_page"):
        _studio(colors, df_ref, color_names, selected_color, fingerprint)


def _studio(colors: dict, df_ref, color_names: list, selected_color: str, fingerprint) -> None:
    ss = st.session_state
    if "ssx_seq" not in ss:
        ss.ssx_seq = [dict(d, elements=list(d["elements"])) for d in DEFAULT_SEQ]
        ss.ssx_names = [selected_color] if selected_color in color_names else color_names[:1]
        ss.ssx_color = None
        ss.ssx_chart = {"show_norm": True, "show_trunc": False}
    ss.ssx_names = [n for n in ss.ssx_names if n in color_names]
    ss.ssx_names_w = list(ss.ssx_names)                       # widgets show the mirrors (they survive view changes)
    for k, v in ss.ssx_chart.items():
        ss[k] = v
    # Work out the editor's state and draw its previews before writing anything: the page then appears in
    # one go instead of growing (and pushing things around) while the slides render.
    names = ss.ssx_names
    nav_names = names or [selected_color]
    raw = ss.get("ssx_editor")
    if isinstance(raw, dict):
        if isinstance(raw.get("seq"), list):
            ss.ssx_seq = clean_seq(raw["seq"])
        if raw.get("color") in nav_names:
            ss.ssx_color = raw["color"]
    if ss.ssx_color not in nav_names:
        ss.ssx_color = selected_color if selected_color in nav_names else nav_names[0]
    name = ss.ssx_color
    options = sb.default_options()
    seq = ss.ssx_seq
    editor_colors = [{"name": n, "label": sl.display_name(n), "samples": [lb for _, lb in samples_of(colors[n])]}
                     for n in nav_names]
    previews = previews_for(seq, colors, name, df_ref, options)
    gallery = gallery_for(colors, name, df_ref, options)
    st.markdown(CSS, unsafe_allow_html=True)

    # ---------------- 1 · colors ----------------
    _heading(1, "Colors", "the deck repeats your slides for each of these, in this order")
    c_names, c_btn = st.columns([10, 2], vertical_alignment="top")
    with c_names:
        st.multiselect("Colors", color_names, key="ssx_names_w", on_change=_on_names,
                       placeholder="", label_visibility="collapsed")
    with c_btn:
        with st.container(horizontal=True, horizontal_alignment="right", gap="medium", key="ssx_links"):
            st.button("All colors", key="ssx_all", on_click=_set_names, args=(color_names,), type="tertiary",
                      disabled=len(ss.ssx_names) == len(color_names))
            st.button("Clear", key="ssx_clear", on_click=_set_names, args=([],), type="tertiary",
                      disabled=not ss.ssx_names)
    # ---------------- 2 · slides (the visual editor) ----------------
    _heading(2, "Slides", "design the slides for one color; every color gets the same")
    with st.container(key="ssx_editor_box"):            # holds the editor's height while it loads
        _editor()(seq=seq, color=name, colors=editor_colors, previews=previews, gallery=gallery,
                  elements=element_info(),
                  key="ssx_editor", default={"seq": seq, "color": name})

    # ---------------- chart options (left) and the build / download actions, right under the slide panel ----------------
    specs = plan(colors, names, seq)
    sig = f"{specs!r}|{options!r}|{fingerprint(names)}"
    built = ss.get("ssx_built")
    fresh = bool(specs) and built is not None and built["sig"] == sig
    go = False
    with st.container(horizontal=True, gap="large", vertical_alignment="top", key="ssx_bottom"):
        with st.container(horizontal=True, gap="large", key="ssx_chart_row"):
            st.toggle("Normalize curves (as in the deck)", key="show_norm", on_change=_on_chart, args=("show_norm",))
            st.toggle("Samples 400–700 nm only", key="show_trunc", on_change=_on_chart, args=("show_trunc",))
        with st.container(gap="small", key="ssx_actions"):
            if not names:
                st.markdown('<div class="ssx-note">Choose at least one color above.</div>', unsafe_allow_html=True)
            elif not specs:
                st.markdown('<div class="ssx-note">No slides yet: add one with New slide.</div>', unsafe_allow_html=True)
            elif fresh:                # downloads first; building again is a small link
                r = built["rendered"]
                st.download_button("Download PowerPoint", data=r.pptx, file_name="Metamerism_slides.pptx",
                                   mime="application/vnd.openxmlformats-officedocument.presentationml.presentation",
                                   type="primary", key="ssx_pptx", on_click="ignore", width="stretch")
                st.download_button("Download PNGs (.zip)", data=r.png_zip, file_name="Metamerism_slides.zip",
                                   mime="application/zip", key="ssx_zip", on_click="ignore", width="stretch")
                with st.container(horizontal=True, horizontal_alignment="center"):
                    go = st.button("Rebuild deck", type="tertiary", key="ssx_build")
            else:
                go = st.button(f"Build deck ({len(specs)} slides)", type="primary", key="ssx_build", width="stretch")
            bar_slot = st.empty()
    if go:
        bar = bar_slot.progress(0.0, text="Drawing slides")
        r = sb.render_show(specs, colors, df_ref, options, png_size=sl.PNG_SIZE,
                           progress=lambda i, n: bar.progress(i / n * 0.9, text=f"Drawing slide {i} of {n}"))
        bar.progress(0.95, text="Making thumbnails")
        thumbs = [sl.png_bytes(sl.draw_png(s, THUMB)) for s in r.slides]
        bar_slot.empty()
        ss.ssx_built = {"sig": sig, "rendered": r, "thumbs": thumbs}
        st.rerun()                     # redraw with the downloads (and "Rebuild" as a link)
    if not fresh:
        return
    r = built["rendered"]
    st.markdown('<div class="ssx-row">Every slide, in order · hover one for full screen</div>',
                unsafe_allow_html=True)
    per_row = 4
    for row in range(0, len(r.specs), per_row):
        t_cols = st.columns(per_row)
        for j in range(per_row):
            i = row + j
            if i < len(r.specs):
                with t_cols[j]:
                    st.image(built["thumbs"][i], width="stretch")
                    st.caption(f"{i + 1:02d}/ {r.specs[i].caption}")
