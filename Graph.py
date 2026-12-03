import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import base64
import html
import os
import colorsys

import color_core as cc
import slides as sl
import slide_studio as ssx

# ==========================================
# 1. INITIAL SETUP & MEMORY
# ==========================================
st.set_page_config(page_title="Color Metamerism Viewer", layout="wide", initial_sidebar_state="collapsed")

if 'app_state' not in st.session_state:
    st.session_state.app_state = 'splash'
if 'colors' not in st.session_state:
    st.session_state.colors = {}            # color name -> color_core.ColorData
if 'lighting_override' not in st.session_state:
    st.session_state.lighting_override = None
if 'load_warnings' not in st.session_state:
    st.session_state.load_warnings = []
if 'upload_key' not in st.session_state:
    st.session_state.upload_key = 0

if 'show_color_overlay' not in st.session_state:
    st.session_state.show_color_overlay = False
if 'custom_colors' not in st.session_state:
    st.session_state.custom_colors = {}
if 'trace_vis' not in st.session_state:
    st.session_state.trace_vis = {}
if 'de_tol' not in st.session_state:
    st.session_state.de_tol = 3.0
if 'dm_tol' not in st.session_state:
    st.session_state.dm_tol = 3.0

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_TYPES = ['xlsx', 'xls', 'xlsm', 'zip']


def get_base64_of_bin_file(filename):
    filepath = os.path.join(SCRIPT_DIR, filename)
    if os.path.exists(filepath):
        with open(filepath, 'rb') as f:
            return base64.b64encode(f.read()).decode()
    return None


def get_text_file(filename):
    filepath = os.path.join(SCRIPT_DIR, filename)
    if os.path.exists(filepath):
        with open(filepath, 'r', encoding='utf-8') as f:
            svg_content = f.read()
            return svg_content.replace('<svg ', '<svg style="width: 100%; height: auto;" ')
    return ""


@st.cache_data
def bundled_reference_lighting():
    return cc.load_reference_lighting(os.path.join(SCRIPT_DIR, "reference_lighting.csv"))


def ingest(uploaded_files):
    """Reads uploaded xlsx / zip / folder files and merges them into the loaded colors."""
    files = [(getattr(f, 'name', 'upload'), f.getvalue()) for f in uploaded_files]
    colors, lighting, warnings = cc.load_inputs(files, existing=st.session_state.colors)
    st.session_state.colors = colors
    if lighting is not None:
        st.session_state.lighting_override = lighting
    st.session_state.load_warnings = warnings
    return colors


def set_overlay_state(state):
    st.session_state.show_color_overlay = state


def toggle_vis_paired(col_name, paired_col):
    """Reverses visibility state for a trace AND its normalized/raw counterpart"""
    current_state = st.session_state.trace_vis.get(col_name, True)
    new_state = not current_state
    st.session_state.trace_vis[col_name] = new_state
    if paired_col:
        st.session_state.trace_vis[paired_col] = new_state


def sync_vis_paired(col_name, paired_col, widget_key):
    """Syncs checkbox state back to memory for a trace AND its counterpart"""
    new_state = st.session_state[widget_key]
    st.session_state.trace_vis[col_name] = new_state
    if paired_col:
        st.session_state.trace_vis[paired_col] = new_state


def sync_color(item_name, widget_key):
    st.session_state.custom_colors[item_name] = st.session_state[widget_key]


# ---------- Deck-style slides (see slides.py) ----------

def _frame_fp(df):
    if df is None:
        return "-"
    return str(int(pd.util.hash_pandas_object(df.astype(str), index=True).sum()))


def data_fingerprint(colors, names, df_ref):
    """Cheap content signature of the colors a slide uses, so renders can be cached / invalidated."""
    parts = [_frame_fp(df_ref)]
    for n in names:
        c = colors.get(n)
        if c is not None:
            parts += [n, _frame_fp(c.spectral), _frame_fp(c.deltae), _frame_fp(c.lab), str(c.standard_name)]
    return "|".join(parts)


@st.cache_data(show_spinner=False, max_entries=24)
def render_snapshot(signature, _spec, _colors, _df_ref, _options, png_size=sl.PNG_SIZE):
    return sl.snapshot(_spec, _colors, _df_ref, _options, png_size=png_size)


def slide_snapshot(make, colors, df_ref, key):
    """'Slide snapshot' popover: one-click PNG / PPTX downloads of the current view as a deck slide.
    make() runs inside the popover (so it can add its own inputs) and returns (SlideSpec, SlideOptions)."""
    with st.popover("Slide snapshot", width="stretch"):
        st.caption("This view as a 16:9 slide in the Metamerism Index deck style: 3840 × 2160 PNG, "
                   "or a one-slide PowerPoint (deck fonts, editable text).")
        spec, options = make()
        sig = f"{spec!r}|{options!r}|{data_fingerprint(colors, [spec.color], df_ref)}"
        stem = f"{spec.color}_{spec.kind}_slide".replace(" ", "_")
        b1, b2 = st.columns(2)
        with b1:
            st.download_button("PNG", data=lambda: render_snapshot(sig, spec, colors, df_ref, options)[0],
                               file_name=f"{stem}.png", mime="image/png", key=f"snap_png_{key}", width="stretch")
        with b2:
            st.download_button("PPTX", data=lambda: render_snapshot(sig, spec, colors, df_ref, options)[1],
                               file_name=f"{stem}.pptx", key=f"snap_pptx_{key}", width="stretch",
                               mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        if st.toggle("Preview", key=f"snap_preview_{key}"):
            with st.spinner("Rendering slide"):
                png, _ = render_snapshot(sig, spec, colors, df_ref, options)
            st.image(png, width="stretch")


# Load Assets
font_medium_b64 = get_base64_of_bin_file("NeueHaasDisplayMediu.ttf")
bg_b64 = get_base64_of_bin_file("Background python app.jpg")
icon_files = ["Calculator Icon.txt", "Bulb Icon.txt", "Coms Icon.txt", "Graph1 Icon.txt", "Graph2 Icon.txt", "Graph3 Icon.txt"]

# ==========================================
# 2. GLOBAL FONT LOADER & ICON SHIELD
# ==========================================
if font_medium_b64:
    st.markdown(f"""
    <style>
    @font-face {{
        font-family: 'NeueHaas';
        src: url(data:font/truetype;base64,{font_medium_b64}) format('truetype');
        font-weight: normal;
        font-style: normal;
    }}

    html, body, p, span, div, h1, h2, h3, h4, h5, h6,
    .stApp, .stButton, .stSelectbox, .stMarkdown,
    .stExpander, .stSlider, .stTextInput, .stMultiSelect,
    .stMetric, .stRadio, .stMarkdown h1, .stMarkdown h2,
    .stMarkdown h3, .stMarkdown h4, .stMarkdown h5, .stMarkdown h6 {{
        font-family: 'NeueHaas', sans-serif !important;
        font-weight: normal !important;
    }}

    .material-symbols-rounded,
    .material-symbols-outlined,
    .material-icons,
    [data-testid="stIconMaterial"] {{
        font-family: "Material Symbols Rounded", "Material Icons" !important;
    }}
    </style>
    """, unsafe_allow_html=True)


# ==========================================
# 3. PAGE 1: THE SPLASH SCREEN
# ==========================================
if st.session_state.app_state == 'splash':

    if bg_b64:
        bg_css = f"background-image: url(data:image/jpeg;base64,{bg_b64});background-size: cover; background-position: center 41%;"
    else:
        bg_css = "background-color: #1a1a1a;"

    st.markdown(f"""
        <style>
        header, [data-testid="stHeader"] {{ display: none !important; }}
        [data-testid="stToolbar"] {{ display: none !important; }}
        .splash-container .block-container {{ padding: 0 !important; max-width: 100% !important; }}

        .splash-container {{
            position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
            display: flex; flex-direction: column; align-items: center; justify-content: center;
            {bg_css}
            z-index: 1; text-align: center; pointer-events: none !important;
        }}

        .title-wrapper {{ position: relative; display: inline-flex; align-items: center; justify-content: center; margin-top: 30px; margin-bottom: 5px; }}
        .splash-container .icon-wrapper {{ position: absolute; width: 147px; left: 995px; top: -0px; margin-top: 0px; }}
        .splash-container .icon-item {{ position: absolute; width: 100%; opacity: 0; animation: cycle 4.2s infinite; }}

        .splash-container .icon-item:nth-child(4) {{ animation-delay: 0.7s; }}
        .splash-container .icon-item:nth-child(1) {{ animation-delay: 1.4s; }}
        .splash-container .icon-item:nth-child(6) {{ animation-delay: 2.1s; }}
        .splash-container .icon-item:nth-child(3) {{ animation-delay: 2.8s; }}
        .splash-container .icon-item:nth-child(5) {{ animation-delay: 3.5s; }}
        .splash-container .icon-item:nth-child(2) {{ animation-delay: 4.2s; }}

        @keyframes cycle {{
            0%, 16.66% {{ opacity: 1; }}
            16.67%, 100% {{ opacity: 0; }}
        }}

        h1.splash-title, .stMarkdown h1.splash-title {{
            font-size: 7.5rem !important; color: #FFFFFF; margin: 0;
            font-family: 'NeueHaas', sans-serif !important; font-weight: normal !important;
            letter-spacing: 0px; white-space: pre-wrap;
        }}

        .splash-container .splash-subtitle {{
            font-size: 1rem; color: #FFFFFF; margin-top: -180px !important; margin-bottom: 450px; font-weight: 300; opacity: 0.70;
        }}

        div:has(> [data-testid="stFileUploader"]) {{
            position: fixed !important; top: 0 !important; left: 0 !important; width: 100vw !important; height: 100vh !important;
            z-index: 99999 !important; opacity: 0.001 !important;
        }}
        [data-testid="stFileUploader"], [data-testid="stFileUploadDropzone"] {{
            position: absolute !important; top: 0 !important; left: 0 !important; width: 100% !important; height: 100% !important;
            z-index: 99999 !important; border: none !important; padding: 0 !important; margin: 0 !important;
        }}
        [data-testid="stFileUploader"] label {{ display: none !important; }}
        [data-testid="stFileUploader"] * {{ cursor: pointer !important; width: 100% !important; height: 100% !important; }}
        </style>
    """, unsafe_allow_html=True)

    icons_html = "".join([f'<div class="icon-item">{get_text_file(f)}</div>' for f in icon_files])

    st.markdown(f"""
    <div class="splash-container">
        <p class="splash-subtitle">Click anywhere or drag Excel files, a .zip, or a folder to begin</p>
        <div class="title-wrapper">
            <div class="icon-wrapper">{icons_html}</div>
            <h1 class="splash-title">see your color with         .</h1>
        </div>
    </div>
    """, unsafe_allow_html=True)

    uploaded_files = st.file_uploader(
        "Upload", type=UPLOAD_TYPES, accept_multiple_files=True,
        key=f"splash_uploader_{st.session_state.upload_key}"
    )

    if uploaded_files:
        ingest(uploaded_files)
        st.session_state.upload_key += 1
        st.session_state.app_state = 'graph'
        st.rerun()


# ==========================================
# 4. PAGE 2: THE VIEWER (editorial redesign — matches the splash page)
# ==========================================
elif st.session_state.app_state == 'graph':

    # ------------------------------------------------------------------
    # Design system (v3): light, one weight, explicit 12-column grid.
    #   Type + space share ONE modular ratio (1.5, a perfect fifth) from a 14 px base:
    #     label 11 · 14 · 21 · 31.5 · 47 · 71 · 106 · display 106→159 (fluid between two steps).
    #     space 8 · 12 · 18 · 27 · 40 · 60 · 90.
    #   Grid: 12 columns, gutter = 20/1440 of the viewport (Obys), page margin = 2 gutters.
    # ------------------------------------------------------------------
    INK, MUTED, HAIR = "#111111", "rgba(17,17,17,0.62)", "rgba(17,17,17,0.16)"
    PAPER = "#F2F2F2"
    # Same semantics as before (pass green / fail red / moderate orange / inconclusive grey),
    # deepened so they keep contrast as text on the light page.
    PASS, FAIL, WARN, GREY = "#2E8B3E", "#D33A2C", "#C8680E", "#6E6E6E"
    VERDICT_COLOR = {"low": PASS, "moderate": WARN, "high": FAIL, "inconclusive": GREY, "unknown": GREY}

    st.markdown(f"""
        <style>
        header, [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"] {{ display: none !important; }}
        /* No fade on elements while a re-run is in flight: the slide builder re-runs on every drop and
           preview request, and the default dimming makes the whole page flash each time. */
        [data-stale="true"], [data-stale="true"] * {{ opacity: 1 !important; transition: none !important; }}

        /* Tokens live on :root: popovers and dropdown lists are portaled outside .stApp. */
        :root {{
            --paper: {PAPER}; --ink: {INK}; --muted: {MUTED}; --hair: {HAIR}; --hair-soft: rgba(17,17,17,0.08);
            --ground: #E6E6E6;
            --ratio: 1.5;
            --fs-label: 11px;                         /* 14 / 1.25: the one sub-base step, uppercase labels */
            --fs-0: 14px;                             /* base: body, tables, buttons */
            --fs-1: calc(var(--fs-0) * var(--ratio)); /* 21   nav, row labels, verdicts */
            --fs-2: calc(var(--fs-1) * var(--ratio)); /* 31.5 sample titles, ΔM */
            --fs-3: calc(var(--fs-2) * var(--ratio)); /* 47   ΔE values */
            --fs-4: calc(var(--fs-3) * var(--ratio)); /* 71 */
            --fs-5: calc(var(--fs-4) * var(--ratio)); /* 106 */
            --fs-6: calc(var(--fs-5) * var(--ratio)); /* 159 */
            --fs-display: clamp(var(--fs-5), 11vw, var(--fs-6));  /* hero spans all 12 columns */
            --sp-1: 8px; --sp-2: 12px; --sp-3: 18px; --sp-4: 27px; --sp-5: 40px; --sp-6: 60px; --sp-7: 90px;
            --cols: 12;
            --gutter: clamp(16px, 1.389vw, 26px);
            --margin: calc(var(--gutter) * 2);
            --ease: 120ms ease;
        }}
        .stApp {{ background: var(--paper) !important; color: var(--ink); }}
        .block-container {{ padding: var(--sp-4) var(--margin) var(--sp-7) var(--margin) !important; max-width: none !important; }}
        [data-testid="stHorizontalBlock"] {{ gap: var(--gutter) !important; }}
        /* Streamlit sizes columns for its own 1rem gap; with the grid gutter they must not wrap (they shrink
           in proportion to their 12-column weights instead). Below 640 px Streamlit stacks them as usual. */
        @media (min-width: 640px) {{ [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; }} }}
        [data-testid="stVerticalBlock"] {{ gap: var(--sp-2); }}
        .stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea {{ font-size: var(--fs-0); }}
        .stApp input, .stApp textarea, [data-baseweb="popover"] li, [data-testid="stPopoverBody"] input {{
            font-family: 'NeueHaas', 'Helvetica Neue', Arial, sans-serif !important; }}
        .stApp [data-testid="stMarkdownContainer"] p {{ color: var(--ink); }}

        /* NeueHaas Display's spaces are narrow: open them up for body text (the huge title keeps its own) */
        .stApp, [data-testid="stPopoverBody"] {{ word-spacing: 0.14em; }}
        .stApp button, [data-testid="stPopoverBody"] button {{ word-spacing: inherit; }}
        .st-key-hero {{ word-spacing: normal; }}

        /* Buttons, after duten.com: every button is a pill. The main action is filled ink; the rest are a
           1px ink outline that fills on hover. Small utilities are underlined text links. One size for all. */
        .stButton button, .stDownloadButton button, [data-testid="stPopoverButton"] {{
            background: transparent !important; border: 1px solid var(--ink) !important; border-radius: 999px !important;
            color: var(--ink) !important; padding: 0 20px !important; min-height: 40px !important; box-shadow: none !important;
            transition: background-color var(--ease), color var(--ease), border-color var(--ease) !important;
        }}
        .stButton button:hover, .stDownloadButton button:hover, [data-testid="stPopoverButton"]:hover {{ background: var(--ink) !important; color: var(--paper) !important; }}
        .stButton button:hover *, .stDownloadButton button:hover *, [data-testid="stPopoverButton"]:hover * {{ color: var(--paper) !important; }}
        .stButton button p, .stDownloadButton button p, [data-testid="stPopoverButton"] p {{ font-size: var(--fs-0) !important; line-height: 1.2 !important; }}
        .stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {{ background: var(--ink) !important; border-color: var(--ink) !important; }}
        .stButton button[kind="primary"] *, .stDownloadButton button[kind="primary"] * {{ color: var(--paper) !important; }}
        .stButton button[kind="primary"]:hover, .stDownloadButton button[kind="primary"]:hover {{ background: #333 !important; border-color: #333 !important; }}
        .stButton button:disabled, .stDownloadButton button:disabled {{ border-color: var(--hair) !important; background: transparent !important; }}
        .stButton button:disabled *, .stDownloadButton button:disabled * {{ color: var(--muted) !important; }}
        .stButton button[kind="tertiary"] {{ border: none !important; border-radius: 0 !important; padding: 0 !important; min-height: 0 !important; background: transparent !important; text-align: left; }}
        .stButton button[kind="tertiary"] p {{ color: var(--ink) !important; text-decoration: underline; text-underline-offset: 4px; text-decoration-thickness: 1px; }}
        .stButton button[kind="tertiary"]:hover {{ background: transparent !important; }}
        .stButton button[kind="tertiary"]:hover p {{ color: var(--muted) !important; }}
        .stButton button[kind="tertiary"]:disabled p {{ color: rgba(17,17,17,0.3) !important; text-decoration: none; }}
        /* Top-bar navigation stays plain text */
        .st-key-topbar .stButton button {{ border: none !important; border-radius: 0 !important; padding: 0 !important; min-height: 0 !important; }}
        .st-key-topbar .stButton button:hover {{ background: transparent !important; }}
        .st-key-topbar .stButton button:hover * {{ color: var(--muted) !important; }}

        /* Popover / dropdown panels: soft rounded sheets that float on a shadow, no outline (duten) */
        [data-baseweb="popover"] {{ z-index: 1000 !important; }}
        [data-baseweb="popover"] > div {{ border-radius: 20px !important; }}
        [data-testid="stPopoverBody"] {{
            background: var(--paper) !important; border: none !important; border-radius: 20px !important;
            box-shadow: 0 16px 48px rgba(17,17,17,0.14), 0 1px 4px rgba(17,17,17,0.06) !important;
            padding: var(--sp-4) !important; min-width: 320px !important; max-width: min(560px, 92vw) !important;
        }}
        [data-testid="stPopoverBody"] > div, [data-testid="stPopoverBody"] [data-testid="stVerticalBlock"] {{ background: var(--paper); }}
        /* Material declaration tables need room: 8 of the 12 columns */
        [data-testid="stPopoverBody"]:has(.fmd) {{ min-width: min(66vw, 960px) !important; max-width: 92vw !important; }}
        .fmd {{ max-height: 52vh; overflow: auto; margin-top: var(--sp-1); }}
        .fmd table {{ border-collapse: collapse; width: 100%; font-size: var(--fs-0); }}
        .fmd th {{ position: sticky; top: 0; background: var(--paper); text-align: left; font-weight: 400; color: var(--muted);
                   font-size: var(--fs-label); letter-spacing: 0.06em; text-transform: uppercase; padding: 0 18px 10px 0; vertical-align: bottom; }}
        .fmd td {{ padding: 9px 18px 9px 0; border-top: 1px solid var(--hair-soft); vertical-align: top; }}
        .fmd table, .fmd thead, .fmd tr, .fmd th {{ border: none !important; }}
        .fmd td {{ border-left: none !important; border-right: none !important; border-bottom: none !important; }}
        [data-baseweb="popover"] ul, [data-baseweb="popover"] [role="listbox"], [data-baseweb="menu"] {{
            background: var(--paper) !important; border: none !important; border-radius: 14px !important;
            box-shadow: 0 12px 36px rgba(17,17,17,0.14), 0 1px 3px rgba(17,17,17,0.06) !important; padding: 6px !important;
        }}
        [data-testid="stSelectboxVirtualDropdown"], [data-testid="stMultiSelectDropdown"] {{
            background: var(--paper) !important; border: none !important; border-radius: 14px !important; overflow: hidden;
            box-shadow: 0 12px 36px rgba(17,17,17,0.14), 0 1px 3px rgba(17,17,17,0.06) !important; z-index: 1000 !important;
        }}
        [data-testid="stSelectboxVirtualDropdown"] [role="option"] {{ color: var(--ink) !important; border-radius: 8px !important; }}
        [data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover,
        [data-testid="stSelectboxVirtualDropdown"] [aria-selected="true"] {{ background: var(--ground) !important; }}
        [data-baseweb="popover"] li, [data-baseweb="popover"] [role="option"] {{ color: var(--ink) !important; background: var(--paper) !important; border-radius: 8px !important; }}
        [data-baseweb="popover"] li:hover, [data-baseweb="popover"] [role="option"]:hover,
        [data-baseweb="popover"] [aria-selected="true"] {{ background: var(--ground) !important; }}
        [data-baseweb="tooltip"] > div, [data-baseweb="tooltip"] [role="tooltip"] {{ background: var(--ink) !important; color: var(--paper) !important; border-radius: 8px !important; }}

        /* Inputs: underline only */
        [data-baseweb="select"] > div, [data-testid="stNumberInputContainer"], [data-baseweb="input"] {{
            background: transparent !important; border: none !important; border-bottom: 1px solid var(--ink) !important; border-radius: 0 !important;
        }}
        [data-testid="stNumberInput"] input {{ color: var(--ink) !important; -webkit-text-fill-color: var(--ink); background: transparent !important; }}
        [data-testid="stNumberInput"] button {{ background: transparent !important; color: var(--ink) !important; border: none !important; }}
        [data-testid="stNumberInput"] button svg {{ color: var(--ink) !important; fill: currentColor; }}
        [data-testid="stNumberInput"] button:hover svg {{ color: var(--paper) !important; }}
        [data-testid="stNumberInput"] button:hover {{ background: var(--ink) !important; color: var(--paper) !important; }}
        [data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label {{ font-size: var(--fs-label) !important; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted) !important; }}
        [data-testid="stCheckbox"] [data-testid="stWidgetLabel"] p, [data-testid="stCheckbox"] label p,
        [data-testid="stRadio"] [role="radiogroup"] [data-testid="stMarkdownContainer"] p {{ font-size: var(--fs-0) !important; text-transform: none; letter-spacing: 0; color: var(--ink) !important; }}

        /* View switcher (segmented control): numbered text links, Obys-index style */
        [data-testid="stButtonGroup"] {{ counter-reset: view; }}
        [data-testid="stButtonGroup"] > div {{ gap: 0 !important; }}
        [data-testid="stButtonGroup"] button {{
            counter-increment: view; background: transparent !important; border: none !important; border-radius: 0 !important;
            box-shadow: none !important; padding: 0 !important; margin-right: var(--sp-5) !important; min-height: 0 !important;
            color: var(--muted) !important; transition: color var(--ease);
        }}
        [data-testid="stButtonGroup"] button p {{ font-size: var(--fs-1) !important; color: inherit !important; }}
        [data-testid="stButtonGroup"] button p::before {{
            content: "0" counter(view); font-size: var(--fs-label); vertical-align: top; margin-right: var(--sp-1); letter-spacing: 0.04em;
        }}
        [data-testid="stButtonGroup"] button[kind$="Active"], [data-testid="stButtonGroup"] button[aria-checked="true"] {{ color: var(--ink) !important; }}
        [data-testid="stButtonGroup"] button:hover {{ color: var(--ink) !important; }}

        /* Multiselect chips: solid ink, paper text (never light-on-light) */
        [data-testid="stMultiSelect"] [data-tag] {{ background: var(--ink) !important; border: none !important; border-radius: 0 !important; }}
        [data-testid="stMultiSelect"] [data-tag] span {{ color: var(--paper) !important; }}
        [data-testid="stMultiSelect"] [data-tag] [role="presentation"], [data-testid="stMultiSelect"] [data-tag] svg {{ color: rgba(242,242,242,0.8) !important; }}
        /* Toggles: off = hairline track with white knob; on = ink track with paper knob */
        [data-testid="stCheckbox"] label > div:not([data-testid]) {{
            background: rgba(17,17,17,0.12) !important; border: 1px solid rgba(17,17,17,0.45) !important; box-sizing: border-box;
        }}
        [data-testid="stCheckbox"] label > div:not([data-testid]) > div {{ background: #FFFFFF !important; box-shadow: 0 0 0 1px rgba(17,17,17,0.35) !important; }}
        [data-testid="stCheckbox"] label[data-selected="true"] > div:not([data-testid]) {{ background: var(--ink) !important; border-color: var(--ink) !important; }}
        [data-testid="stCheckbox"] label[data-selected="true"] > div:not([data-testid]) > div {{ background: var(--paper) !important; box-shadow: none !important; }}
        /* Radios: ink ring; selected = ink disc with a paper centre */
        [data-testid="stRadioOption"] > div > div:first-child {{ background: transparent !important; border: 1.5px solid var(--ink) !important; box-sizing: border-box; }}
        [data-testid="stRadioOption"] > div > div:first-child > div {{ background: transparent !important; }}
        [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child {{ background: var(--ink) !important; }}
        [data-testid="stRadioOption"][data-selected="true"] > div > div:first-child > div {{
            background: var(--paper) !important; width: 40% !important; height: 40% !important; border-radius: 50% !important;
        }}
        /* Expanders: hairline top rule, no box */
        [data-testid="stExpander"] details {{ border: none !important; border-top: 1px solid var(--ink) !important; border-radius: 0 !important; background: transparent !important; }}
        [data-testid="stExpander"] summary {{ padding-left: 0 !important; padding-right: 0 !important; }}
        [data-testid="stExpander"] summary p {{ font-size: var(--fs-0) !important; }}
        /* Inside panels, fields are soft white pills (like the Slideshow color search), not underlines */
        [data-testid="stPopoverBody"] [data-testid="stNumberInputContainer"], [data-testid="stPopoverBody"] [data-testid="stSelectbox"] div[role="group"] {{
            background: #FFFFFF !important; border: none !important; border-radius: 999px !important; padding-left: 6px !important; min-height: 40px;
        }}
        [data-testid="stPopoverBody"] [data-testid="stNumberInput"] button {{ border-radius: 50% !important; width: 28px !important; height: 28px !important; margin-right: 4px; align-self: center; }}
        /* Line colors: two columns of round swatches, name beside each */
        .st-key-gs_colors {{ display: grid !important; grid-template-columns: 1fr 1fr; gap: 12px 18px !important; margin-top: var(--sp-1); }}
        .st-key-gs_colors [data-testid="stColorPicker"] {{ display: flex; flex-direction: row-reverse; justify-content: flex-end; align-items: center; gap: 10px; }}
        .st-key-gs_colors [data-testid="stWidgetLabel"] {{ margin: 0 !important; padding: 0 !important; min-height: 0 !important; height: 28px; display: flex; align-items: center; }}
        .st-key-gs_colors [data-testid="stWidgetLabel"] p {{ margin: 0 !important; line-height: 1 !important; }}
        .st-key-gs_colors [data-testid="stWidgetLabel"] p {{ font-size: var(--fs-0) !important; text-transform: none !important; letter-spacing: 0 !important; color: var(--ink) !important; }}
        .st-key-gs_colors [data-testid="stColorPicker"] > button {{ border: none !important; padding: 0 !important; background: none !important; flex: none; }}
        .st-key-gs_colors [data-testid="stColorPickerBlock"] {{ width: 28px !important; height: 28px !important; border-radius: 50% !important; border: none !important; }}
        /* File uploader (Add data): a soft grey well, the button an outline pill like every other one */
        [data-testid="stFileUploaderDropzone"] {{
            background: var(--ground) !important; border: none !important; border-radius: 16px !important;
            padding: var(--sp-3) !important; gap: var(--sp-3) !important; align-items: center !important;
        }}
        [data-testid="stFileUploaderDropzone"] * {{ color: var(--ink) !important; }}
        [data-testid="stFileUploaderDropzone"] button {{
            background: transparent !important; border: 1px solid var(--ink) !important; border-radius: 999px !important;
            min-height: 40px !important; padding: 0 20px !important; font-size: var(--fs-0) !important; word-spacing: inherit;
            transition: background-color var(--ease), color var(--ease) !important;
        }}
        [data-testid="stFileUploaderDropzone"] button:hover {{ background: var(--ink) !important; }}
        [data-testid="stFileUploaderDropzone"] button:hover * {{ color: var(--paper) !important; fill: var(--paper) !important; }}
        [data-testid="stFileUploaderDropzone"] button svg {{ display: none !important; }}
        [data-testid="stFileUploaderDropzoneInstructions"] span, [data-testid="stFileUploaderDropzoneInstructions"] small,
        [data-testid="stFileUploaderDropzoneInstructions"] div {{
            color: var(--muted) !important; font-size: var(--fs-label) !important; font-weight: 400 !important;
            letter-spacing: 0.06em; text-transform: uppercase;
        }}
        [data-testid="stFileUploaderDropzoneInstructions"] svg {{ display: none !important; }}
        [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p, .stCaption {{ color: var(--muted) !important; opacity: 1 !important; font-size: var(--fs-0) !important; }}
        [data-testid="stProgress"] div[role="progressbar"] > div > div {{ background: var(--ink) !important; }}
        [data-testid="stImage"] img {{ border-radius: 0 !important; }}

        .eyebrow {{ font-size: var(--fs-label); letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); line-height: 1.4; }}
        .eyebrow b {{ font-weight: normal; color: var(--ink); }}
        .hairline {{ border-top: 1px solid var(--hair); margin: 0; }}
        .rule {{ border-top: 1px solid var(--ink); margin: 0; }}
        .bar {{ height: var(--sp-1); background: var(--ink); margin: 0; }}
        .gap-3 {{ height: var(--sp-3); }} .gap-4 {{ height: var(--sp-4); }} .gap-5 {{ height: var(--sp-5); }} .gap-6 {{ height: var(--sp-6); }}

        /* Top bar */
        .st-key-topbar {{ padding-bottom: var(--sp-2); border-bottom: 1px solid var(--ink); }}
        .st-key-topbar .eyebrow {{ color: var(--ink); }}
        .st-key-topbar .eyebrow span {{ color: var(--muted); }}

        /* Hero: index row, then the color name at display size (it is the searchable color selector) */
        .st-key-hero {{ padding: var(--sp-5) 0 0 0; gap: 0 !important; }}
        .st-key-hero [data-testid="stSelectbox"] {{ margin: var(--sp-2) 0 0 -0.06em; }}
        .st-key-hero [data-testid="stSelectbox"] [data-baseweb="select"] > div,
        .st-key-hero [data-testid="stSelectbox"] [role="group"] {{
            background: transparent !important; border: none !important; border-bottom: 1px solid transparent !important;
            border-radius: 0 !important; box-shadow: none !important; padding: 0 !important; min-height: 0 !important;
            height: auto !important; cursor: pointer; outline: none !important; transition: border-color var(--ease);
        }}
        .st-key-hero [data-testid="stSelectbox"] [role="group"]:hover {{ border-bottom: 1px solid var(--hair) !important; }}
        .st-key-hero [data-testid="stSelectbox"] input {{
            font-family: 'NeueHaas', 'Helvetica Neue', Arial, sans-serif !important; font-size: var(--fs-display) !important;
            line-height: 1.0 !important; height: auto !important; color: var(--ink) !important; -webkit-text-fill-color: var(--ink);
            letter-spacing: -0.035em !important; padding: 0 0 0.04em 0 !important; margin: 0 !important;
            caret-color: var(--muted); cursor: pointer; text-overflow: ellipsis;
        }}
        .st-key-hero [data-testid="stSelectbox"] input::placeholder {{ color: var(--hair) !important; -webkit-text-fill-color: rgba(17,17,17,0.3); }}
        .st-key-hero [data-testid="stSelectbox"] button {{ background: transparent !important; border: none !important; padding: 0 var(--sp-1) !important; }}
        .st-key-hero [data-testid="stSelectbox"] button svg {{ width: var(--fs-3) !important; height: var(--fs-3) !important;
            color: var(--muted); opacity: 0; transition: opacity var(--ease); }}
        .st-key-hero [data-testid="stSelectbox"] [role="group"]:hover button svg,
        .st-key-hero [data-testid="stSelectbox"] [role="group"]:focus-within button svg {{ opacity: 1; }}
        /* meta: an Obys-style index line on the 12-column grid */
        .meta {{ display: grid; grid-template-columns: repeat(12, 1fr); column-gap: var(--gutter);
                 border-top: 1px solid var(--ink); margin-top: var(--sp-4); padding: var(--sp-2) 0 var(--sp-5) 0; }}
        .meta > div {{ grid-column: span 2; }}
        .meta > div.w4 {{ grid-column: span 4; }}
        .meta .k {{ font-size: var(--fs-label); letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); margin-bottom: var(--sp-1); }}
        .meta .v {{ font-size: var(--fs-1); line-height: 1.2; }}

        /* Section heads under the view nav */
        .st-key-viewnav {{ border-bottom: 1px solid var(--ink); padding-bottom: var(--sp-2); margin-bottom: var(--sp-4); }}

        /* Summary rows: 12-col grid; head spans 4, each light spans 2 */
        .smp {{ display: grid; grid-template-columns: repeat(12, 1fr); column-gap: var(--gutter);
                border-top: 1px solid var(--hair); padding: var(--sp-4) 0 var(--sp-4) 0; }}
        .smp-head {{ grid-column: span 4; display: grid; grid-template-columns: 1fr 3fr; column-gap: var(--gutter); align-content: start; }}
        .smp-no {{ font-size: var(--fs-label); letter-spacing: 0.06em; color: var(--muted); padding-top: 0.6em; }}
        .smp-title {{ font-size: var(--fs-2); line-height: 1.1; color: var(--ink); letter-spacing: -0.01em; }}
        .smp-id {{ display: block; font-size: var(--fs-label); letter-spacing: 0.06em; color: var(--muted); margin-top: var(--sp-1); }}
        .verdict {{ font-size: var(--fs-1); display: inline-flex; align-items: center; gap: var(--sp-1); margin-top: var(--sp-3); }}
        .verdict i {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; }}
        .smp-grid {{ grid-column: span 8; display: grid; grid-template-columns: repeat(4, 1fr); column-gap: var(--gutter); }}
        .smp-col {{ border-left: 1px solid var(--hair); padding-left: var(--sp-2); }}
        .light {{ font-size: var(--fs-label); letter-spacing: 0.06em; color: var(--muted); margin-bottom: var(--sp-2); }}
        .val {{ display: flex; align-items: baseline; gap: var(--sp-1); }}
        .val b {{ font-weight: normal; font-size: var(--fs-3); line-height: 1.0; letter-spacing: -0.03em; font-variant-numeric: tabular-nums; }}
        .val.small b {{ font-size: var(--fs-1); line-height: 1.4; letter-spacing: -0.01em; }}
        .val em {{ font-style: normal; font-size: var(--fs-label); color: var(--muted); }}
        .status {{ font-size: var(--fs-label); margin-top: var(--sp-2); letter-spacing: 0.06em; text-transform: uppercase; }}
        .smp.empty {{ display: block; color: var(--muted); }}

        /* Tables: Obys list — hairlines, small type, right-aligned tabular numbers */
        table.ov {{ width: 100%; border-collapse: collapse; font-size: var(--fs-0); }}
        table.ov th {{ text-align: right; font-weight: normal; font-size: var(--fs-label); letter-spacing: 0.06em; color: var(--muted);
                       padding: var(--sp-2) var(--sp-2) var(--sp-1) 0; border-bottom: 1px solid var(--ink); text-transform: uppercase; }}
        table.ov td {{ text-align: right; padding: var(--sp-2) var(--sp-2) var(--sp-2) 0; border-bottom: 1px solid var(--hair);
                       color: var(--ink); font-variant-numeric: tabular-nums; }}
        table.ov th:nth-child(-n+2), table.ov td:nth-child(-n+2) {{ text-align: left; }}
        table.ov tr.sel td {{ background: var(--ground); }}
        table.ov tr:hover td {{ background: rgba(17,17,17,0.04); }}

        /* All colors: collapsible list on the 12-col grid
           (color / sample 3 · ΔE D65 1 · three lights 2 each · risk 2) */
        details.allc > summary, details.ac-grp > summary {{ list-style: none; cursor: pointer; }}
        details.allc > summary::-webkit-details-marker, details.ac-grp > summary::-webkit-details-marker {{ display: none; }}
        details.allc > summary {{ border-top: 1px solid var(--ink); padding-top: var(--sp-2); display: block; }}
        details.allc > summary:hover {{ color: var(--ink); }}
        .pm {{ display: inline-block; width: 1.4em; color: var(--ink); }}
        .pm::before {{ content: ""; display: inline-block; width: 5px; height: 5px; border-right: 1.5px solid currentColor;
                       border-bottom: 1.5px solid currentColor; transform: translateY(-2px) rotate(-45deg); }}
        details[open] > summary .pm::before {{ transform: translateY(-3px) rotate(45deg); }}
        details.allc[open] > summary {{ margin-bottom: var(--sp-3); }}
        .ac-row {{ display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); column-gap: var(--gutter); align-items: baseline;
                   padding: var(--sp-2) 0; border-bottom: 1px solid var(--hair); font-size: var(--fs-0);
                   font-variant-numeric: tabular-nums; color: var(--ink); }}
        .ac-row > span {{ grid-column: span 2; text-align: right; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
        .ac-row > span:nth-child(1) {{ grid-column: span 3; text-align: left; }}
        .ac-row > span:nth-child(2) {{ grid-column: span 1; }}
        .ac-row > span:nth-child(6) {{ text-align: left; padding-left: var(--sp-3); }}
        .ac-row small {{ font-size: var(--fs-label); letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); margin-left: var(--sp-2); }}
        .ac-row em {{ font-style: normal; padding-left: 1.4em; }}
        .ac-hd {{ border-bottom: 1px solid var(--ink); padding-top: 0; }}
        .ac-hd > span {{ font-size: var(--fs-label); letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted); }}
        details.ac-grp > summary.ac-row {{ font-size: var(--fs-0); }}
        details.ac-grp > summary.ac-row:hover {{ background: rgba(17,17,17,0.04); }}
        details.ac-grp.sel > summary.ac-row {{ background: var(--ground); }}
        .ac-row .r {{ display: inline-flex; align-items: center; gap: 6px; }}
        .ac-row .r i {{ width: 7px; height: 7px; border-radius: 50%; display: inline-block; }}

        /* Matrix: label spans 4 columns, each light spans 2 (4 + 4x2 = 12) */
        .mx {{ display: grid; align-items: start; row-gap: var(--sp-4); column-gap: var(--gutter); margin: var(--sp-4) 0 var(--sp-5) 0; }}
        .mx .hd {{ text-align: left; border-bottom: 1px solid var(--ink); padding-bottom: var(--sp-1); }}
        .mx .rl {{ font-size: var(--fs-1); color: var(--ink); border-top: 1px solid var(--hair); padding-top: var(--sp-2); align-self: stretch; }}
        .mx .cell {{ display: block; }}
        .mx details {{ text-align: left; }}
        .mx summary {{ list-style: none; cursor: pointer; display: block; }}
        .mx summary::-webkit-details-marker {{ display: none; }}
        .mx .dot {{ width: 100%; aspect-ratio: 3 / 2; box-shadow: inset 0 0 0 1px rgba(17,17,17,0.08); }}
        .mx .lab {{ font-size: var(--fs-label); letter-spacing: 0.04em; line-height: 1.6; margin-top: var(--sp-1); color: var(--muted); font-variant-numeric: tabular-nums; }}

        /* Plotly sits on the grid edge-to-edge */
        [data-testid="stPlotlyChart"] {{ border-top: 1px solid var(--hair); padding-top: var(--sp-2); }}

        /* ---------- Feedback that is not motion (always on) ---------- */
        .stApp button:focus-visible, .stApp summary:focus-visible, .stApp input:focus-visible,
        .stApp [role="radio"]:focus-visible, .stApp [role="checkbox"]:focus-visible, .stApp a:focus-visible,
        [data-testid="stPopoverBody"] button:focus-visible {{
            outline: 2px solid var(--ink) !important; outline-offset: 2px !important; box-shadow: none !important;
        }}
        .st-key-hero input:focus-visible {{ outline: none !important; }}
        .st-key-hero [data-testid="stSelectbox"] [role="group"]:has(input:focus-visible) {{ border-bottom: 1px solid var(--ink) !important; }}
        /* View links: underline grows from the left on the active view */
        [data-testid="stButtonGroup"] button p {{
            background: linear-gradient(currentColor, currentColor) no-repeat 0 100% / 0 1px; padding-bottom: 2px;
        }}
        [data-testid="stButtonGroup"] button[kind$="Active"] p, [data-testid="stButtonGroup"] button[aria-checked="true"] p {{ background-size: 100% 1px; }}
        [data-testid="stButtonGroup"] button:hover p {{ background-size: 100% 1px; }}
        /* Download buttons: a check after a mouse click, until focus moves on */
        .stDownloadButton button:focus:not(:focus-visible) p::after {{ content: " ✓"; }}
        /* Spinner / progress in the page's ink */
        [data-testid="stSpinner"] i, [data-testid="stSpinnerIcon"] {{ border-color: var(--hair) !important; border-top-color: var(--ink) !important; }}
        [data-testid="stSpinner"] p {{ font-size: var(--fs-label) !important; letter-spacing: 0.06em; text-transform: uppercase; color: var(--muted) !important; }}
        .mx summary .dot {{ transform-origin: center; }}

        /* ---------- Motion: orientation and feedback only, ≤ 200 ms, never looping ---------- */
        @media (prefers-reduced-motion: no-preference) {{
            :root {{ interpolate-size: allow-keywords; }}
            @keyframes v3-fade {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}
            /* `translate`, not `transform`: popper positions these panels with an inline transform */
            @keyframes v3-pop {{ from {{ opacity: 0; translate: 0 -4px; }} to {{ opacity: 1; translate: 0 0; }} }}
            /* view switch: the view container is keyed per view, so this runs once per switch */
            [class*="st-key-view_"] {{ animation: v3-fade 180ms ease-out both; }}
            [data-testid="stButtonGroup"] button p {{ transition: background-size 180ms ease, color 150ms ease; }}
            /* popovers and dropdowns */
            [data-testid="stPopoverBody"], [data-testid="stSelectboxVirtualDropdown"], [data-baseweb="popover"] [role="listbox"] {{
                animation: v3-pop 120ms ease-out both;
            }}
            /* expand / collapse: height + opacity, chevron rotates */
            details::details-content {{
                block-size: 0; opacity: 0; overflow: clip;
                transition: block-size 180ms ease, opacity 180ms ease, content-visibility 180ms allow-discrete;
            }}
            details[open]::details-content {{ block-size: auto; opacity: 1; }}
            .pm::before {{ transition: transform 150ms ease; }}
            [data-testid="stExpander"] summary svg {{ transition: transform 150ms ease; }}
            /* hover feedback */
            .ac-row, table.ov td, .mx .rl {{ transition: background-color 120ms ease, color 120ms ease; }}
            .mx summary .dot {{ transition: transform 150ms ease; }}
            .mx summary:hover .dot {{ transform: scale(1.03); }}
            .mx details[open] .lab {{ animation: v3-fade 150ms ease-out both; }}
            [data-testid="stMultiSelect"] [data-tag] {{ transition: opacity 120ms ease; }}
            [data-testid="stMultiSelect"] [data-tag]:hover {{ opacity: 0.85; }}
            [data-testid="stCheckbox"] label > div:not([data-testid]), [data-testid="stRadioOption"] > div > div:first-child {{
                transition: background-color 120ms ease, border-color 120ms ease;
            }}
            /* changed values cross-fade: markdown re-renders (and so re-animates) only when its content changes */
            .meta .v, .smp, .mx .dot, .ac-grp {{ animation: v3-fade 160ms ease-out both; }}
            .stDownloadButton button:focus:not(:focus-visible) p::after {{ animation: v3-fade 150ms ease-out both; }}
        }}
        @media (prefers-reduced-motion: reduce) {{
            .stApp *, .stApp *::before, .stApp *::after, [data-testid="stPopoverBody"] {{ transition: none !important; animation-duration: 0.01ms !important; }}
        }}
        </style>
    """, unsafe_allow_html=True)

    colors = st.session_state.colors
    df_ref = st.session_state.lighting_override if st.session_state.lighting_override is not None else bundled_reference_lighting()

    # ---------- Top bar ----------
    if not colors:
        st.markdown('<div class="eyebrow">Nothing to show</div>', unsafe_allow_html=True)
        st.write("No color data was found in the upload. Use the extractor's per-color Excel files, or a zip / folder of them.")
        if st.button("Back to upload"):
            st.session_state.app_state = 'splash'
            st.session_state.upload_key += 1
            st.rerun()
        st.stop()

    color_names = sorted(colors, key=str.lower)
    if st.session_state.get("selected_color") not in color_names:
        st.session_state.selected_color = color_names[0]

    n_samples = sum(len(c.trials) for c in colors.values())
    with st.container(key="topbar"):
        bar_back, bar_title, bar_count, bar_add = st.columns([2, 4, 4, 2], vertical_alignment="center")
        with bar_back:
            if st.button("← Upload"):
                st.session_state.app_state = 'splash'
                st.session_state.colors = {}
                st.session_state.lighting_override = None
                st.session_state.load_warnings = []
                st.session_state.upload_key += 1
                st.rerun()
        with bar_title:
            st.markdown('<div class="eyebrow">Color metamerism viewer</div>', unsafe_allow_html=True)
        with bar_count:
            st.markdown(f'<div class="eyebrow">{len(color_names)} color{"s" if len(color_names) != 1 else ""} '
                        f'<span>/ {n_samples} sample{"s" if n_samples != 1 else ""} loaded</span></div>', unsafe_allow_html=True)
        with bar_add:
            with st.popover("Add data", width="stretch"):
                st.caption("Excel files or .zip archives, or a whole folder. Colors with the same name are merged.")
                more_files = st.file_uploader("Files or zips", type=UPLOAD_TYPES, accept_multiple_files=True,
                                              key=f"add_files_{st.session_state.upload_key}")
                more_dir = st.file_uploader("Folder", type=UPLOAD_TYPES, accept_multiple_files="directory",
                                            key=f"add_dir_{st.session_state.upload_key}")
                if more_files or more_dir:
                    ingest(list(more_files or []) + list(more_dir or []))
                    st.session_state.upload_key += 1
                    st.rerun()

    # ---------- Hero: the big color name is the color selector (type to search) ----------
    idx_now = color_names.index(st.session_state.selected_color) + 1
    hero = st.container(key="hero")
    with hero:
        # No swatches here: the title spans the full 12 columns; the color itself lives in the Matrix view.
        st.markdown(f'<div class="eyebrow">Color <b>{idx_now:02d}</b> / {len(color_names):02d} · type to search</div>',
                    unsafe_allow_html=True)
        selected_color = st.selectbox("Color", color_names, key="selected_color", label_visibility="collapsed")
        hero_meta = st.empty()

    color = colors[selected_color]
    trials = color.trials
    de_tol, dm_tol = st.session_state.de_tol, st.session_state.dm_tol
    evals = [(t, cc.evaluate_trial(t, de_tol, dm_tol)) for t in trials]

    meta = [("Standard", html.escape(color.standard_name.replace("_", " ")) if color.standard_name else "—", "w4"),
            ("Samples", str(len(trials)) if trials else "—", ""),
            ("Spectral curves", str(len(color.spectral.columns) - 1) if color.spectral is not None else "—", "")]
    if evals:
        worst = max((e['verdict'] for _, e in evals), key=lambda v: ["unknown", "low", "inconclusive", "moderate", "high"].index(v.key))
        meta.append(("Overall", f'<span style="color:{VERDICT_COLOR[worst.key]}">{worst.label}</span>', "w4"))
    else:
        meta.append(("Overall", "—", "w4"))
    hero_meta.markdown('<div class="meta">' + "".join(
        f'<div class="{w}"><div class="k">{k}</div><div class="v">{v}</div></div>' for k, v, w in meta) + '</div>',
        unsafe_allow_html=True)

    if st.session_state.load_warnings:
        with st.expander(f"{len(st.session_state.load_warnings)} note(s) from the last upload"):
            for w in st.session_state.load_warnings:
                st.write(f"- {w}")

    with st.container(key="viewnav"):
        view = st.segmented_control("View", ["Spectra", "Summary", "Matrix", "Slideshow"], default="Spectra",
                                    key="view", label_visibility="collapsed") or "Spectra"

    # Each view lives in a container keyed by the view, so it mounts fresh (and fades in once) only
    # when the view changes; ordinary reruns inside a view keep the same DOM and do not replay it.
    with st.container(key=f"view_{view.lower()}"):
        # ==========================================
        # SUMMARY
        # ==========================================
        if view == "Summary":
            STATUS_TEXT = {"low": ("Pass", PASS), "moderate": ("Watch", WARN), "high": ("Fail", FAIL), "unknown": ("—", GREY)}

            def val(v, ok, muted, small=False, unit="ΔE"):
                if v is None:
                    return f'<div class="val{" small" if small else ""}"><b style="color:{GREY}">—</b><em>{unit}</em></div>'
                c = GREY if muted else (PASS if ok else FAIL)
                return f'<div class="val{" small" if small else ""}"><b style="color:{c}">{v:.2f}</b><em>{unit}</em></div>'

            def sample_html(no, trial, ev):
                inconclusive = ev["verdict"].key == "inconclusive"
                cols = []
                d65_status = ("Pass", PASS) if ev["d65_ok"] else (("Fail", FAIL) if ev["d65_ok"] is False else ("—", GREY))
                cols.append(f'<div class="smp-col"><div class="light">D65</div>{val(ev["d65"], ev["d65_ok"], False)}'
                            f'<div class="status" style="color:{d65_status[1]}">{d65_status[0]}</div></div>')
                for ill in cc.SUPPLEMENTAL:
                    lt = ev["lights"][ill]
                    txt, c = ("", GREY) if inconclusive else STATUS_TEXT[lt["status"]]
                    cols.append(
                        f'<div class="smp-col"><div class="light">{cc.ILLUMINANT_LABELS[ill]}</div>'
                        f'{val(lt["dE"], lt["dE_ok"], inconclusive)}{val(lt["dM"], lt["dM_ok"], inconclusive, small=True, unit="ΔM")}'
                        f'<div class="status" style="color:{c}">{txt}</div></div>'
                    )
                v = ev["verdict"]
                return (
                    f'<div class="smp"><div class="smp-head"><div class="smp-no">{no:02d}</div><div>'
                    f'<div class="smp-title">{html.escape(trial.label)}</div>'
                    f'<span class="smp-id">{html.escape(trial.name)}</span>'
                    f'<div class="verdict" style="color:{VERDICT_COLOR[v.key]}"><i style="background:{VERDICT_COLOR[v.key]}"></i>{v.label}</div></div></div>'
                    f'<div class="smp-grid">{"".join(cols)}</div></div>'
                )

            def fmd_for(material):
                m = material.lower()
                for key, sheet in color.fmd.items():
                    k = key.lower()
                    if k == m or k in m.replace("-", "_").replace(" ", "_").split("_") or m.startswith(k):
                        return sheet
                return None

            def show_fmd(sheet):
                meta_items = {k: v for k, v in sheet.meta.items() if v is not None and str(v).strip().lower() != "n/a"}
                if meta_items:
                    st.caption(" · ".join(f"{k}: {v}" for k, v in meta_items.items()))
                # A plain table: soft row rules, no grid (st.dataframe draws a boxed spreadsheet)
                cell = lambda v: "" if pd.isna(v) else html.escape(str(v))
                head = "".join(f"<th>{html.escape(str(c))}</th>" for c in sheet.table.columns)
                body = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row) + "</tr>"
                               for row in sheet.table.itertuples(index=False))
                st.markdown(f'<div class="fmd"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>',
                            unsafe_allow_html=True)

            head_l, head_r, head_snap = st.columns([8, 2, 2], vertical_alignment="bottom")
            with head_l:
                st.markdown(f'<div class="eyebrow">Metamerism check · ΔE and ΔM limit {de_tol:.1f} / {dm_tol:.1f}, '
                            f'values rounded to 0.1</div>', unsafe_allow_html=True)
            with head_r:
                with st.popover("Limits", width="stretch"):
                    st.number_input("ΔE limit", min_value=0.1, step=0.1, format="%.1f", key="de_tol")
                    st.number_input("ΔM limit", min_value=0.1, step=0.1, format="%.1f", key="dm_tol")
                    st.caption("Per light: both pass = Pass · one fails = Watch (moderate) · both fail = Fail (high). "
                               "If ΔE at D65 fails the check is Inconclusive.")
            with head_snap:
                def make_card():
                    # Colors are the deck's own (slides.DECK_*); nothing here changes them.
                    layouts = {"verdict": "Verdict card (deck slides 54–57)", "card": "Card + graph (deck slides 32–49)"}
                    kind = st.radio("Layout", list(layouts), format_func=layouts.get, key="snap_layout")
                    trial = trials[0].name if trials else None
                    if len(trials) > 1:
                        labels = {t.name: t.label for t in trials}
                        trial = st.selectbox("Sample", list(labels), format_func=labels.get, key=f"snap_trial_{selected_color}")
                    spec = sl.SlideSpec(kind, selected_color, sl.display_name(selected_color), trial=trial)
                    return spec, sl.SlideOptions(de_tol=de_tol, dm_tol=dm_tol)
                slide_snapshot(make_card, colors, df_ref, "summary")

            if not trials:
                st.markdown(f'<div class="smp empty">No ΔE table for this color. Process its Overview '
                            f'screenshot with the extractor to add the DeltaE sheet.</div>', unsafe_allow_html=True)
            st.markdown('<div class="gap-3"></div>', unsafe_allow_html=True)
            for no, (trial, ev) in enumerate(evals, 1):
                st.markdown(sample_html(no, trial, ev), unsafe_allow_html=True)
                sheet = fmd_for(trial.material) if color.fmd else None
                if sheet is not None:
                    with st.popover(f"Material declaration — {trial.label}"):
                        show_fmd(sheet)

            # All colors: a native <details> list (no rerun), grouped per color; each group collapses too.
            groups = []
            for name in color_names:
                evs = [(t.label, cc.evaluate_trial(t, de_tol, dm_tol)) for t in colors[name].trials]
                if evs:
                    groups.append((name, evs))
            n_rows = sum(len(e) for _, e in groups)
            if groups:
                rank = ["unknown", "low", "inconclusive", "moderate", "high"]
                f = lambda v: "—" if v is None else f"{v:.2f}"
                vcell = lambda v: f'<span class="r" style="color:{VERDICT_COLOR[v.key]}"><i style="background:{VERDICT_COLOR[v.key]}"></i>{v.label}</span>'
                hdr = "".join(f"<span>{h}</span>" for h in ["Color / sample", "ΔE D65"] +
                              [f"ΔE / ΔM {cc.ILLUMINANT_LABELS[i]}" for i in cc.SUPPLEMENTAL] + ["Risk"])
                body = []
                for name, evs in groups:
                    worst = max((ev["verdict"] for _, ev in evs), key=lambda v: rank.index(v.key))
                    cur = name == selected_color
                    sample_rows = []
                    for label, ev in evs:
                        cells = [f'<em>{html.escape(label)}</em>', f(ev["d65"])]
                        cells += [f'{f(ev["lights"][i]["dE"])} / {f(ev["lights"][i]["dM"])}' for i in cc.SUPPLEMENTAL]
                        cells.append(vcell(ev["verdict"]))
                        sample_rows.append('<div class="ac-row">' + "".join(f"<span>{c}</span>" for c in cells) + "</div>")
                    head = [f'<span class="pm"></span>{html.escape(name)}<small>{len(evs)} sample{"s" if len(evs) != 1 else ""}</small>',
                            "", "", "", "", vcell(worst)]
                    body.append(f'<details class="ac-grp{" sel" if cur else ""}"{" open" if cur else ""}>'
                                '<summary class="ac-row">' + "".join(f"<span>{c}</span>" for c in head) + '</summary>'
                                + "".join(sample_rows) + '</details>')
                st.markdown(
                    '<div class="gap-6"></div><details class="allc"><summary class="eyebrow"><span class="pm"></span>'
                    f'All colors · <b>{len(groups)}</b> colors / <b>{n_rows}</b> samples</summary>'
                    f'<div class="ac-row ac-hd">{hdr}</div>{"".join(body)}</details>', unsafe_allow_html=True)

        # ==========================================
        # MATRIX
        # ==========================================
        elif view == "Matrix":
            m_cols, m_rows = cc.color_matrix(color)
            if not m_rows:
                st.markdown(f'<div class="smp empty">No L*a*b* values for this color. The matrix needs the LAB '
                            f'sheet from the extractor; samples also need the DeltaE sheet.</div>', unsafe_allow_html=True)
            else:
                top_l, top_r = st.columns([10, 2], vertical_alignment="bottom")
                with top_l:
                    st.markdown('<div class="eyebrow">Exact sRGB rendering of each L*a*b* value · click a swatch for its values</div>',
                                unsafe_allow_html=True)
                with top_r, st.container(horizontal=True, horizontal_alignment="right"):
                    show_all = st.toggle("Show all values", value=False)
                grid = [f'<div class="mx" style="grid-template-columns: 4fr repeat({len(m_cols)}, 2fr);"><div></div>']
                grid += [f'<div class="hd eyebrow">{cc.ILLUMINANT_LABELS[i]}</div>' for i in m_cols]
                for label, sw in m_rows:
                    grid.append(f'<div class="rl">{html.escape(label)}</div>')
                    for ill in m_cols:
                        if ill not in sw:
                            grid.append(f'<div class="cell" style="color:{MUTED}">—</div>')
                            continue
                        s = sw[ill]
                        L, a, b = s.lab
                        gamut = "" if s.in_gamut else "<br>outside sRGB, clipped"
                        grid.append(
                            f'<div class="cell"><details{" open" if show_all else ""}><summary>'
                            f'<div class="dot" style="background:{s.hex}" title="L* {L:.2f}  a* {a:.2f}  b* {b:.2f}"></div></summary>'
                            f'<div class="lab">L* {L:.2f}<br>a* {a:.2f}<br>b* {b:.2f}<br>{s.hex}{gamut}</div></details></div>'
                        )
                grid.append("</div>")
                st.markdown("".join(grid), unsafe_allow_html=True)

                title = f"{selected_color} · {cc.standard_row_label(color)}" if color.standard_name else selected_color
                lab_rows = [{"Sample": label, "Light": ill, "L*": s.lab[0], "a*": s.lab[1], "b*": s.lab[2],
                             "sRGB": s.hex, "In sRGB gamut": s.in_gamut} for label, sw in m_rows for ill, s in sw.items()]
                st.markdown('<div class="rule"></div><div class="gap-3"></div>', unsafe_allow_html=True)
                d1, d2, d3, _, d4 = st.columns([2, 2, 2, 4, 2])
                with d1:
                    st.download_button("Download PDF", data=cc.matrix_pdf(title, m_cols, m_rows, show_lab=True),
                                       file_name=f"{selected_color}_Color_Matrix.pdf", mime="application/pdf", width="stretch")
                with d2:
                    st.download_button("Download SVG", data=cc.matrix_svg(title, m_cols, m_rows, show_lab=True),
                                       file_name=f"{selected_color}_Color_Matrix.svg", mime="image/svg+xml", width="stretch")
                with d3:
                    st.download_button("Download CSV", data=pd.DataFrame(lab_rows).to_csv(index=False),
                                       file_name=f"{selected_color}_LAB.csv", mime="text/csv", width="stretch")
                with d4:
                    slide_snapshot(lambda: (sl.SlideSpec("matrix", selected_color, sl.display_name(selected_color)),
                                            sl.SlideOptions(show_lab=show_all)), colors, df_ref, "matrix")

        # ==========================================
        # SPECTRA
        # ==========================================
        elif view == "Spectra":
            df_color = color.spectral
            if df_color is None or len(df_color.columns) < 2:
                st.markdown(f'<div class="smp empty">No spectral reflectance data for this color.</div>',
                            unsafe_allow_html=True)
            else:
                normalized_cols = [c for c in df_color.columns if "normalized" in str(c).lower()]
                raw_cols = [c for c in df_color.columns if "normalized" not in str(c).lower() and c != "WL (nm)"]
                ref_options = df_ref.columns[1:].tolist() if df_ref is not None else []
                LIGHT_DEFAULTS = ['#4A4A4A', '#C4553B', '#3E8466', '#6E5A9C']

                ctl_l, ctl_r, ctl_snap = st.columns([8, 2, 2], vertical_alignment="bottom")
                with ctl_l:
                    st.markdown('<div class="eyebrow" style="margin-bottom:var(--sp-1)">Reference lighting</div>', unsafe_allow_html=True)
                    light_cols = st.columns(max(len(ref_options), 1))
                    selected_refs = [r for i, r in enumerate(ref_options)
                                     if light_cols[i].toggle(r, key=f"ref_toggle_{r}")]
                with ctl_r:
                    with st.popover("Graph settings", width="stretch"):
                        auto_scale_y = st.toggle("Auto-scale y axis", value=False)
                        plot_normalized = st.toggle("Plot normalized values", value=False, disabled=not normalized_cols)
                        truncate_color = st.toggle("Limit samples to 400–700 nm", value=True)
                        truncate_light = st.toggle("Limit lighting to 400–700 nm", value=False)
                        st.markdown('<div class="eyebrow" style="margin-top:var(--sp-3)">Line colors</div>', unsafe_allow_html=True)
                        active_cols = normalized_cols if plot_normalized else raw_cols
                        # Default: each sample in its own L*a*b* color, adjusted to read on the light page; samples
                        # of near-identical color get a lightness shift and a dash (cc.spectral_line_styles).
                        line_styles = cc.spectral_line_styles(color, active_cols, "light")
                        defaults = {}
                        swatches = st.container(key="gs_colors")         # two columns of round swatches
                        for i, c in enumerate(active_cols):
                            r, g, b = colorsys.hls_to_rgb(i / max(len(active_cols), 1), 0.42, 0.55)
                            defaults[c] = line_styles.get(c, (None, None))[0] or \
                                "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))
                            swatches.color_picker(c, value=st.session_state.custom_colors.get(c, defaults[c]), key=f"v2_cp_{c}",
                                                  on_change=sync_color, args=(c, f"v2_cp_{c}"))
                        light_defaults = LIGHT_DEFAULTS
                        for i, r in enumerate(ref_options):
                            swatches.color_picker(r, value=st.session_state.custom_colors.get(r, light_defaults[i % 4]), key=f"v2_cp_ref_{r}",
                                                  on_change=sync_color, args=(r, f"v2_cp_ref_{r}"))
                        st.markdown('<div class="eyebrow" style="margin:var(--sp-3) 0 var(--sp-1)">Image export</div>', unsafe_allow_html=True)
                        ew, eh, es = st.columns(3, gap="small")
                        export_width = ew.number_input("Width (px)", min_value=500, value=1920, step=100)
                        export_height = eh.number_input("Height (px)", min_value=300, value=1080, step=100)
                        export_scale = es.number_input("Scale", min_value=1.0, value=2.0, step=0.5)
                        if st.session_state.lighting_override is not None:
                            st.caption("Using the Reference Lighting sheet from your upload.")
                with ctl_snap:
                    # Same curves, lighting and ranges as the graph below, drawn in the deck's chart style.
                    spectra_chart = sl.ChartOptions(
                        normalized=bool(plot_normalized and normalized_cols),
                        truncate_samples=truncate_color, truncate_lights=truncate_light,
                        x_range=(float(df_color["WL (nm)"].min()), float(df_color["WL (nm)"].max()))
                        if (truncate_color or truncate_light) else None,
                        y_range=None if auto_scale_y else (0.0, 1.0),
                        line_colors=dict(st.session_state.custom_colors), light_columns=list(selected_refs))
                    slide_snapshot(lambda: (sl.SlideSpec("graph", selected_color, sl.display_name(selected_color)),
                                            sl.SlideOptions(chart=spectra_chart)), colors, df_ref, "spectra")
                if not active_cols:
                    active_cols = raw_cols

                fig = make_subplots(specs=[[{"secondary_y": True}]])
                mask = (df_color["WL (nm)"] >= 400) & (df_color["WL (nm)"] <= 700) if truncate_color else slice(None)
                for i, c in enumerate(active_cols):
                    y = df_color.loc[mask, c] if truncate_color else df_color[c]
                    x = df_color.loc[mask, "WL (nm)"] if truncate_color else df_color["WL (nm)"]
                    if not plot_normalized:
                        y = y / 100.0
                    fig.add_trace(go.Scatter(x=x, y=y, mode="lines", name=c,
                                             line=dict(width=2.2, color=st.session_state.custom_colors.get(c, defaults.get(c)),
                                                       dash=line_styles.get(c, (None, None))[1] or "solid")),
                                  secondary_y=False)
                if selected_refs:
                    xcol = df_ref.columns[0]
                    for i, r in enumerate(ref_options):
                        if r not in selected_refs:
                            continue
                        sub = df_ref[(df_ref[xcol] >= 400) & (df_ref[xcol] <= 700)] if truncate_light else df_ref
                        fig.add_trace(go.Scatter(x=sub[xcol], y=sub[r], mode="lines", name=r, legendgroup="light",
                                                 line=dict(width=1.4, dash="dot",
                                                           color=st.session_state.custom_colors.get(r, LIGHT_DEFAULTS[i % 4]))),
                                      secondary_y=True)
                axis = dict(gridcolor="rgba(17,17,17,0.08)", zeroline=False, linecolor=INK, ticks="outside", tickcolor=HAIR,
                            automargin=True, showticklabels=True,
                            tickfont=dict(color="rgba(17,17,17,0.62)", size=11), title_font=dict(color="rgba(17,17,17,0.62)", size=11))
                fig.update_layout(
                    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=640,
                    font=dict(family="NeueHaas, Helvetica Neue, Arial, sans-serif", color=INK),
                    margin=dict(l=8, r=8, t=40, b=8), hovermode="x unified", uirevision=selected_color,
                    hoverlabel=dict(bgcolor=PAPER, bordercolor=INK, font=dict(color=INK, size=12)),
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, font=dict(size=14, color=INK), bgcolor="rgba(0,0,0,0)"),
                )
                fig.update_xaxes(title_text="Wavelength (nm)", **axis)
                if truncate_color or truncate_light:
                    fig.update_xaxes(range=[df_color["WL (nm)"].min(), df_color["WL (nm)"].max()])
                fig.update_yaxes(title_text="Relative reflectance" if plot_normalized else "Reflectance", secondary_y=False, **axis)
                if not auto_scale_y:
                    fig.update_yaxes(range=[0, 1], secondary_y=False)
                fig.update_yaxes(title_text="Relative power (reference lighting)", secondary_y=True, showgrid=False,
                                 **{k: v for k, v in axis.items() if k != "gridcolor"})
                st.plotly_chart(fig, theme=None, width="stretch", config={
                    "displaylogo": False,
                    "toImageButtonOptions": {"format": "png", "filename": f"{selected_color}_Reflectance",
                                             "height": export_height, "width": export_width, "scale": export_scale},
                })

        # ==========================================
        # SLIDESHOW (deck slides 32-49 without 34, 37, 40, 41)
        # ==========================================
        else:
            ssx.studio(colors, df_ref, color_names, selected_color,
                       lambda names: data_fingerprint(colors, names, df_ref))
