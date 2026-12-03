"""Data loading, metamerism scoring and LAB->sRGB rendering for the Color Metamerism Viewer.

Kept free of Streamlit so it can be unit-tested and reused.

Input workbooks come from the iColorDataExtractor. The current format is one workbook per color
(usually delivered as a zip):
    <Color>        WL (nm) | Band | Housing (XE) | ...           spectral reflectance (%)
    LAB            A1 = standard name, rows D65 / TL84-10 / CWF / LEDB2-10, cols L* a* b* C* h*
    DeltaE         Trial Name | Illuminance | DL* .. DE* | MI-(1,2) | MI-(1,3) | MI-(1,4)
    FMD_<Material> Full Material Declaration (header block + table with CAS # / CAS Name)
Older formats are also accepted: multi-color workbooks (one sheet per color, optional
"... Normalized" columns and an embedded "Reference Lighting" sheet) and sheets where the
Trial Name table sits to the right of the spectra.
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Illuminants
# ---------------------------------------------------------------------------

ILLUMINANTS = ["D65", "TL84", "CWF", "LEDB2"]
ILLUMINANT_LABELS = {"D65": "D65", "TL84": "TL84", "CWF": "CWF", "LEDB2": "LEDB2"}
SUPPLEMENTAL = ["TL84", "CWF", "LEDB2"]
# Color iControl reports MI-(1,n) on each trial's D65 row: illuminant 1 = D65 vs illuminant n.
MI_COLUMNS = {"TL84": "MI-(1,2)", "CWF": "MI-(1,3)", "LEDB2": "MI-(1,4)"}


def canonical_illuminant(label) -> str | None:
    """Maps the many spellings (D65-10, TL84-10, F02-10 (CWF), CWF, LEDB2-10, LED-B2...) to a key."""
    if label is None or (isinstance(label, float) and np.isnan(label)):
        return None
    u = str(label).upper().replace(" ", "")
    if "TL84" in u or "F11" in u:
        return "TL84"
    if "CWF" in u or "F02" in u or u.startswith("F2"):
        return "CWF"
    if "LED" in u or "B2" in u:
        return "LEDB2"
    if "D65" in u:
        return "D65"
    return None


# ---------------------------------------------------------------------------
# Value parsing helpers
# ---------------------------------------------------------------------------

_NUM_RE = re.compile(r"[+-]?\d+(?:[.,]\d+)?")


def parse_number(value) -> float | None:
    """'0.10 L' -> 0.10, '-0.89 G' -> -0.89, 0.01 -> 0.01, 'N/A' / None -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float, np.integer, np.floating)):
        return None if pd.isna(value) else float(value)
    m = _NUM_RE.search(str(value))
    if not m:
        return None
    return float(m.group(0).replace(",", "."))


def round1(value: float) -> float:
    """Rounds half-up to one decimal, the way values are read off the report (3.04 -> 3.0, 3.05 -> 3.1)."""
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _is_blank(v) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, str) and not v.strip())


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Trial:
    name: str                      # e.g. OliveDrab_XE
    label: str                     # e.g. Housing (XE)
    material: str                  # e.g. XE / Band
    deltas: dict = field(default_factory=dict)   # illum -> {'dL','da','db','dC','dH','dE'}
    mi: dict = field(default_factory=dict)       # supplemental illum -> ΔM


@dataclass
class ColorData:
    name: str
    spectral: pd.DataFrame | None = None
    standard_name: str | None = None
    lab: pd.DataFrame | None = None          # index = ILLUMINANTS subset, cols L* a* b* C* h*
    deltae: pd.DataFrame | None = None       # raw DeltaE table as in the workbook
    fmd: dict = field(default_factory=dict)  # material -> FmdSheet
    sources: list = field(default_factory=list)

    @property
    def trials(self) -> list[Trial]:
        return parse_trials(self.deltae, self.name) if self.deltae is not None else []


@dataclass
class FmdSheet:
    material: str
    meta: dict
    table: pd.DataFrame


# ---------------------------------------------------------------------------
# Input expansion (zip / folder / xlsx)
# ---------------------------------------------------------------------------

EXCEL_EXTS = (".xlsx", ".xlsm", ".xls")


def _skip_member(path: str) -> bool:
    base = os.path.basename(path)
    return (
        path.startswith("__MACOSX")
        or "/__MACOSX/" in path
        or base.startswith(".")
        or base.startswith("~$")
    )


def expand_inputs(files: list[tuple[str, bytes]], _depth: int = 0) -> list[tuple[str, bytes]]:
    """Flattens uploaded files: zips (including nested zips) are opened, non-Excel files dropped."""
    out = []
    for name, data in files:
        lower = name.lower()
        if _skip_member(name):
            continue
        if lower.endswith(".zip") and _depth < 3:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    members = [
                        (info.filename, zf.read(info))
                        for info in zf.infolist()
                        if not info.is_dir() and not _skip_member(info.filename)
                    ]
                out.extend(expand_inputs(members, _depth + 1))
            except zipfile.BadZipFile:
                continue
        elif lower.endswith(EXCEL_EXTS):
            out.append((name, data))
    return out


# ---------------------------------------------------------------------------
# Sheet classification and parsing
# ---------------------------------------------------------------------------

def _sheet_kind(sheet_name: str) -> str:
    s = sheet_name.strip().lower()
    if "reference lighting" in s:
        return "lighting"
    if s == "lab":
        return "lab"
    if s.replace(" ", "").replace("_", "") in ("deltae", "δe", "de"):
        return "deltae"
    if s.startswith("fmd") or "_fmd" in s or " fmd" in s:
        return "fmd"
    return "color"


def _find_cell(raw: pd.DataFrame, text: str):
    target = text.strip().lower()
    for r in range(raw.shape[0]):
        for c in range(raw.shape[1]):
            v = raw.iat[r, c]
            if isinstance(v, str) and v.strip().lower() == target:
                return r, c
    return None


def _block_from(raw: pd.DataFrame, r0: int, c0: int) -> pd.DataFrame:
    """Reads a table whose header starts at (r0, c0): header extends right until a blank header,
    rows extend down until a fully blank row."""
    c1 = c0
    while c1 < raw.shape[1] and not _is_blank(raw.iat[r0, c1]):
        c1 += 1
    header = [str(raw.iat[r0, c]).strip() for c in range(c0, c1)]
    rows = []
    for r in range(r0 + 1, raw.shape[0]):
        vals = [raw.iat[r, c] for c in range(c0, c1)]
        if all(_is_blank(v) for v in vals):
            break
        rows.append(vals)
    return pd.DataFrame(rows, columns=header)


def parse_spectral(raw: pd.DataFrame) -> pd.DataFrame | None:
    """Spectral block: 'WL (nm)' column plus the contiguous numeric columns next to it."""
    pos = None
    for label in ("WL (nm)", "Wavelength (nm)", "WL", "Wavelength"):
        pos = _find_cell(raw, label)
        if pos:
            break
    if not pos:
        return None
    df = _block_from(raw, *pos)
    df = df.rename(columns={df.columns[0]: "WL (nm)"})
    df["WL (nm)"] = pd.to_numeric(df["WL (nm)"], errors="coerce")
    df = df.dropna(subset=["WL (nm)"])
    keep = ["WL (nm)"]
    for col in df.columns[1:]:
        vals = pd.to_numeric(df[col], errors="coerce")
        if vals.notna().any():
            df[col] = vals
            keep.append(col)
    df = df[keep]
    # Duplicate header names would break column selection later.
    df = df.loc[:, ~pd.Index(df.columns).duplicated()]
    return df.reset_index(drop=True) if len(keep) > 1 else None


def parse_lab(raw: pd.DataFrame) -> tuple[str | None, pd.DataFrame | None]:
    """LAB sheet -> (standard name, DataFrame indexed by canonical illuminant)."""
    pos = _find_cell(raw, "L*")
    if not pos:
        return None, None
    r0, c_l = pos
    name_cell = raw.iat[r0, c_l - 1] if c_l >= 1 else None
    standard = None if _is_blank(name_cell) or str(name_cell).strip().lower() in ("standard name", "illuminant") else str(name_cell).strip()
    cols = []
    c = c_l
    while c < raw.shape[1] and not _is_blank(raw.iat[r0, c]):
        cols.append(str(raw.iat[r0, c]).strip())
        c += 1
    records, order = {}, ["D65", "TL84", "CWF", "LEDB2"]
    for i, r in enumerate(range(r0 + 1, raw.shape[0])):
        label = raw.iat[r, c_l - 1] if c_l >= 1 else None
        vals = [parse_number(raw.iat[r, c_l + k]) for k in range(len(cols))]
        if all(v is None for v in vals):
            break
        key = canonical_illuminant(label)
        if key is None and i == 0:
            key = "D65"           # first row is the standard itself (= D65)
            if standard is None and not _is_blank(label):
                standard = str(label).strip()
        if key is None and i < len(order):
            key = order[i]
        if key:
            records[key] = dict(zip(cols, vals))
    if not records:
        return standard, None
    df = pd.DataFrame.from_dict(records, orient="index")
    df = df.reindex([k for k in ILLUMINANTS if k in df.index])
    for col in ("L*", "a*", "b*"):
        if col not in df.columns:
            return standard, None
    return standard, df


def parse_deltae(raw: pd.DataFrame) -> pd.DataFrame | None:
    pos = _find_cell(raw, "Trial Name")
    if not pos:
        return None
    df = _block_from(raw, *pos)
    return df if not df.empty else None


def parse_fmd(raw: pd.DataFrame, material: str) -> FmdSheet | None:
    pos = _find_cell(raw, "CAS #")
    if not pos:
        return None
    r0, _ = pos
    # Header row: every non-blank cell in r0; data rows until a fully blank row.
    header_cols = [c for c in range(raw.shape[1]) if not _is_blank(raw.iat[r0, c])]
    header = [re.sub(r"\s+", " ", str(raw.iat[r0, c])).strip() for c in header_cols]
    rows = []
    for r in range(r0 + 1, raw.shape[0]):
        vals = [raw.iat[r, c] for c in header_cols]
        if all(_is_blank(v) for v in vals):
            break
        rows.append(vals)
    table = pd.DataFrame(rows, columns=header)
    table = table.loc[:, ~pd.Index(table.columns).duplicated()]
    table = table.dropna(axis=1, how="all")
    # Header block above the table: label/value pairs (Manufacturer, MPN, IPN, ...).
    meta = {}
    for r in range(0, r0):
        for c in range(raw.shape[1] - 1):
            k = raw.iat[r, c]
            if isinstance(k, str) and k.strip() in _FMD_META_KEYS:
                v = raw.iat[r, c + 1]
                meta[k.strip()] = None if _is_blank(v) else v
    return FmdSheet(material=material, meta=meta, table=table)


_FMD_META_KEYS = {"Manufacturer", "IPN", "MPN", "Description", "Part Mass (mg)", "User Defined 1"}


def _fmd_material(sheet_name: str, color: str | None) -> str:
    s = sheet_name.strip()
    if color and s.lower().startswith(color.lower()):
        s = s[len(color):]
    s = re.sub(r"(?i)^[\s_]*fmd[\s_]*", "", s.strip(" _"))
    s = re.sub(r"(?i)[\s_]*fmd$", "", s)
    return s.strip(" _") or "Material"


# ---------------------------------------------------------------------------
# Workbook loading
# ---------------------------------------------------------------------------

def _read_raw(xls: pd.ExcelFile, sheet: str) -> pd.DataFrame:
    return pd.read_excel(xls, sheet_name=sheet, header=None)


def load_workbook(name: str, data: bytes) -> tuple[list[ColorData], pd.DataFrame | None, list[str]]:
    """Returns (colors, reference lighting override or None, warnings)."""
    warnings = []
    try:
        xls = pd.ExcelFile(io.BytesIO(data))
    except Exception as exc:  # corrupt / password protected / not really Excel
        return [], None, [f"{os.path.basename(name)}: could not be read ({exc})"]

    stem = os.path.splitext(os.path.basename(name))[0]
    kinds = {s: _sheet_kind(s) for s in xls.sheet_names}
    color_sheets = [s for s, k in kinds.items() if k == "color"]
    lighting = None

    colors: dict[str, ColorData] = {}
    for sheet in color_sheets:
        raw = _read_raw(xls, sheet)
        spectral = parse_spectral(raw)
        embedded_de = parse_deltae(raw)  # old extractor put the Trial Name table beside the spectra
        if spectral is None and embedded_de is None:
            continue
        colors[sheet] = ColorData(name=sheet.strip(), spectral=spectral, deltae=embedded_de, sources=[name])

    # Which color do LAB / DeltaE / FMD sheets belong to?
    if len(colors) == 1:
        owner = next(iter(colors.values()))
    elif stem in colors:
        owner = colors[stem]
    elif not colors and any(k in ("lab", "deltae", "fmd") for k in kinds.values()):
        owner = ColorData(name=stem.replace(" Output", "").strip(), sources=[name])
        colors[owner.name] = owner
    else:
        owner = None

    for sheet, kind in kinds.items():
        if kind == "lighting":
            df = pd.read_excel(xls, sheet_name=sheet)
            if df.shape[1] >= 2:
                lighting = df
            continue
        if kind == "color":
            continue
        if owner is None:
            warnings.append(f"{os.path.basename(name)}: sheet '{sheet}' skipped (can't tell which color it belongs to)")
            continue
        raw = _read_raw(xls, sheet)
        if kind == "lab":
            std, lab = parse_lab(raw)
            if lab is not None:
                owner.lab, owner.standard_name = lab, std or owner.standard_name
            else:
                warnings.append(f"{owner.name}: LAB sheet found but could not be read")
        elif kind == "deltae":
            de = parse_deltae(raw)
            if de is not None:
                owner.deltae = de
        elif kind == "fmd":
            fmd = parse_fmd(raw, _fmd_material(sheet, owner.name))
            if fmd is not None:
                owner.fmd[fmd.material] = fmd
            else:
                warnings.append(f"{owner.name}: FMD sheet '{sheet}' has no 'CAS #' table")

    return list(colors.values()), lighting, warnings


def merge_color(into: ColorData, other: ColorData) -> None:
    """Combines two ColorData for the same color (e.g. the same color uploaded twice or split
    across files). Later uploads win for LAB / DeltaE; spectral columns are unioned."""
    if other.spectral is not None:
        if into.spectral is None:
            into.spectral = other.spectral
        else:
            new_cols = [c for c in other.spectral.columns if c not in into.spectral.columns]
            if new_cols:
                into.spectral = into.spectral.merge(other.spectral[["WL (nm)"] + new_cols], on="WL (nm)", how="outer")
            # identical column names: replace with the newer data
            for c in other.spectral.columns:
                if c != "WL (nm)" and c not in new_cols:
                    into.spectral = into.spectral.drop(columns=[c]).merge(other.spectral[["WL (nm)", c]], on="WL (nm)", how="outer")
            into.spectral = into.spectral.sort_values("WL (nm)").reset_index(drop=True)
    if other.lab is not None:
        into.lab = other.lab
        into.standard_name = other.standard_name or into.standard_name
    if other.deltae is not None:
        into.deltae = other.deltae
    into.fmd.update(other.fmd)
    into.sources.extend(s for s in other.sources if s not in into.sources)


def load_inputs(files: list[tuple[str, bytes]], existing: dict | None = None):
    """Loads uploaded files (xlsx / zip / folder contents) into {color: ColorData}.
    Returns (colors, lighting_override, warnings)."""
    colors: dict[str, ColorData] = dict(existing or {})
    lighting = None
    warnings = []
    excel_files = expand_inputs(files)
    if not excel_files:
        warnings.append("No Excel files found in the upload.")
    for name, data in excel_files:
        loaded, light, warns = load_workbook(name, data)
        warnings.extend(warns)
        if light is not None:
            lighting = light
        for cd in loaded:
            key = next((k for k in colors if k.lower() == cd.name.lower()), None)
            if key is None:
                colors[cd.name] = cd
            else:
                merge_color(colors[key], cd)
    return colors, lighting, warnings


# ---------------------------------------------------------------------------
# Trials / metamerism
# ---------------------------------------------------------------------------

def trial_material(trial_name: str, color: str) -> str:
    s = str(trial_name).strip()
    if s.lower().startswith(color.lower()):
        s = s[len(color):]
    return s.strip(" _-") or s


def trial_label(material: str) -> str:
    return "Band" if material.lower() == "band" else f"Housing ({material})"


def parse_trials(deltae: pd.DataFrame, color: str) -> list[Trial]:
    cols = {c.strip().upper().replace(" ", ""): c for c in deltae.columns}

    def col(*names):
        for n in names:
            if n in cols:
                return cols[n]
        return None

    c_trial, c_ill = col("TRIALNAME"), col("ILLUMINANCE", "ILLUMINANT")
    c_dl, c_da, c_db = col("DL*", "DL"), col("DA*", "DA"), col("DB*", "DB")
    c_dc, c_dh, c_de = col("DC*", "DC"), col("DH*", "DH"), col("DE*", "DE")
    trials, current, idx_in_trial = [], None, 0
    for _, row in deltae.iterrows():
        tname = row[c_trial] if c_trial else None
        if not _is_blank(tname):
            material = trial_material(tname, color)
            current = Trial(name=str(tname).strip(), label=trial_label(material), material=material)
            trials.append(current)
            idx_in_trial = 0
            for illum, mi_col in MI_COLUMNS.items():
                key = col(mi_col.replace(" ", "").upper())
                if key is not None:
                    v = parse_number(row[key])
                    if v is not None:
                        current.mi[illum] = v
        if current is None:
            continue
        illum = canonical_illuminant(row[c_ill]) if c_ill else None
        if illum is None:
            illum = ILLUMINANTS[idx_in_trial] if idx_in_trial < len(ILLUMINANTS) else None
        idx_in_trial += 1
        if illum is None:
            continue
        current.deltas[illum] = {
            k: parse_number(row[c]) if c is not None else None
            for k, c in (("dL", c_dl), ("da", c_da), ("db", c_db), ("dC", c_dc), ("dH", c_dh), ("dE", c_de))
        }
    return trials


@dataclass
class Verdict:
    key: str     # low / moderate / high / inconclusive / unknown
    label: str
    color: str


VERDICTS = {
    "low": Verdict("low", "Low Risk", "#70AD47"),
    "moderate": Verdict("moderate", "Moderate Risk", "#ED7D31"),
    "high": Verdict("high", "High Risk", "#FF0000"),
    "inconclusive": Verdict("inconclusive", "Inconclusive", "#9E9E9E"),
    "unknown": Verdict("unknown", "No ΔE data", "#9E9E9E"),
}
_SEVERITY = ["unknown", "low", "moderate", "high"]


def passes(value: float | None, threshold: float) -> bool | None:
    """Values are compared after rounding to one decimal: 3.04 -> 3.0 passes a threshold of 3."""
    if value is None:
        return None
    return round1(value) <= threshold


def evaluate_trial(trial: Trial, de_tol: float = 3.0, dm_tol: float = 3.0) -> dict:
    """Implements the 'Proposed Metamerism Check' from the Metamerism Index deck.

    Per supplemental light: Low if ΔE and ΔM both pass, Moderate if one fails, High if both fail.
    The card's verdict is the worst supplemental status. If ΔE at D65 fails, the check is
    Inconclusive (the sample doesn't match the standard even under daylight)."""
    d65 = trial.deltas.get("D65", {}).get("dE")
    d65_ok = passes(d65, de_tol)
    per_light = {}
    for ill in SUPPLEMENTAL:
        de = trial.deltas.get(ill, {}).get("dE")
        dm = trial.mi.get(ill)
        de_ok, dm_ok = passes(de, de_tol), passes(dm, dm_tol)
        known = [x for x in (de_ok, dm_ok) if x is not None]
        if not known:
            status = "unknown"
        else:
            fails = sum(1 for x in known if not x)
            status = "high" if fails == 2 else "moderate" if fails == 1 else "low"
        per_light[ill] = {"dE": de, "dM": dm, "dE_ok": de_ok, "dM_ok": dm_ok, "status": status}
    if d65_ok is False:
        overall = "inconclusive"
    else:
        overall = max((v["status"] for v in per_light.values()), key=_SEVERITY.index, default="unknown")
        if d65_ok is None and overall == "unknown":
            overall = "unknown"
    return {"d65": d65, "d65_ok": d65_ok, "lights": per_light, "verdict": VERDICTS[overall]}


def trial_lab(color: ColorData, trial: Trial) -> dict:
    """Absolute L*a*b* of a trial under each light = standard LAB + (DL*, Da*, Db*)."""
    out = {}
    if color.lab is None:
        return out
    for ill in ILLUMINANTS:
        if ill not in color.lab.index:
            continue
        std = color.lab.loc[ill]
        d = trial.deltas.get(ill)
        if not d or any(d.get(k) is None for k in ("dL", "da", "db")):
            continue
        out[ill] = (std["L*"] + d["dL"], std["a*"] + d["da"], std["b*"] + d["db"])
    return out


def standard_lab(color: ColorData) -> dict:
    if color.lab is None:
        return {}
    return {ill: (r["L*"], r["a*"], r["b*"]) for ill, r in color.lab.iterrows() if not pd.isna(r["L*"])}


# ---------------------------------------------------------------------------
# LAB -> sRGB
# ---------------------------------------------------------------------------

# CIE L*a*b* is decoded with the sRGB reference white (D65, 2°) so each LAB triplet is rendered
# literally, exactly as a colour-managed app would show that L*a*b* value.
_WHITE_D65 = np.array([95.047, 100.0, 108.883])
_XYZ_TO_LINEAR_SRGB = np.array([
    [3.2404542, -1.5371385, -0.4985314],
    [-0.9692660, 1.8760108, 0.0415560],
    [0.0556434, -0.2040259, 1.0572252],
])


def lab_to_srgb(L: float, a: float, b: float) -> tuple[tuple[int, int, int], bool]:
    """Returns ((r, g, b) 0-255, in_gamut)."""
    fy = (L + 16.0) / 116.0
    fx = fy + a / 500.0
    fz = fy - b / 200.0
    eps, kappa = 216 / 24389, 24389 / 27

    def finv(t):
        t3 = t ** 3
        return t3 if t3 > eps else (116 * t - 16) / kappa

    xr, zr = finv(fx), finv(fz)
    yr = fy ** 3 if L > kappa * eps else L / kappa
    xyz = np.array([xr, yr, zr]) * _WHITE_D65 / 100.0
    lin = _XYZ_TO_LINEAR_SRGB @ xyz
    in_gamut = bool(np.all(lin >= -1e-4) and np.all(lin <= 1 + 1e-4))
    lin = np.clip(lin, 0.0, 1.0)
    srgb = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.power(lin, 1 / 2.4) - 0.055)
    rgb = tuple(int(round(float(v) * 255)) for v in srgb)
    return rgb, in_gamut


def rgb_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


# ---------------------------------------------------------------------------
# Graph line colors from each sample's own L*a*b*
# ---------------------------------------------------------------------------

def _tokens(s: str) -> frozenset:
    return frozenset(t for t in re.split(r"[^a-z0-9]+", str(s).lower()) if t)


def lab_from_reflectance(wavelengths, reflectance_percent) -> tuple | None:
    """CIE L*a*b* (D65, 2°) of a reflectance curve in %, via colour-science. None if unavailable."""
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import colour
            wl = np.asarray(wavelengths, dtype=float)
            r = np.asarray(reflectance_percent, dtype=float) / 100.0
            ok = np.isfinite(wl) & np.isfinite(r)
            if ok.sum() < 5:
                return None
            sd = colour.SpectralDistribution(dict(zip(wl[ok], r[ok])))
            sd = sd.copy().align(colour.SpectralShape(360, 780, 10))
            cmfs = colour.MSDS_CMFS["CIE 1931 2 Degree Standard Observer"]
            xyz = colour.sd_to_XYZ(sd, cmfs, colour.SDS_ILLUMINANTS["D65"]) / 100.0
            wp = colour.CCS_ILLUMINANTS["CIE 1931 2 Degree Standard Observer"]["D65"]
            L, a, b = colour.XYZ_to_Lab(xyz, wp)
            return float(L), float(a), float(b)
    except Exception:
        return None


def column_lab(color: ColorData, column: str) -> tuple | None:
    """D65 L*a*b* of the sample a spectral column shows: the standard for the reference column
    ('Housing (Ref)'), the matching trial ('Band', 'Housing (GVX)' <-> Citron_GVX ...) otherwise,
    and the column's own spectrum when the workbook has no LAB / DeltaE data."""
    base = re.sub(r"(?i)\s*normalized$", "", str(column)).strip()
    if "ref" in _tokens(base) or "reference" in _tokens(base) or "standard" in _tokens(base):
        lab = standard_lab(color).get("D65")
        if lab is not None:
            return tuple(float(v) for v in lab)
    want = _tokens(base) - {"housing"}
    for t in color.trials:
        if _tokens(t.label) - {"housing"} == want or _tokens(t.material) == want:
            lab = trial_lab(color, t).get("D65")
            if lab is not None:
                return tuple(float(v) for v in lab)
    df = color.spectral
    if df is not None:
        src = base if base in df.columns else column if column in df.columns else None
        if src is not None:
            vals = df[src]
            if "normalized" in str(src).lower():
                return None
            return lab_from_reflectance(df["WL (nm)"], vals)
    return None


def visible_line_color(lab, background: str = "light") -> str:
    """The sample's own color as an sRGB line color that reads on the given background.
    Hue is kept. On white, pale colors are darkened to L* 58 (about 3:1 contrast) and given back
    some chroma so whites / creams / pastels don't turn into the same grey; dark colors stay.
    On a dark background, dark colors are lightened to L* 60 instead."""
    L, a, b = (float(v) for v in lab)
    C, h = float(np.hypot(a, b)), float(np.arctan2(b, a))
    if background == "light":
        if L > 58.0:
            C = min(70.0, C * (1.0 + (L - 58.0) / 25.0)) if C >= 3 else C
            L = 58.0
    else:
        if L < 60.0:
            L = 60.0
    rgb, _ = lab_to_srgb(L, C * np.cos(h), C * np.sin(h))
    return rgb_hex(rgb)


# Dash styles (plotly names) used to tell apart samples whose colors are still close.
SAMPLE_DASHES = [None, "longdash", "dashdot", "dot"]


def line_styles(labs: list, background: str = "light") -> list:
    """[(hex, dash)] for a set of samples of (usually) one color. Each gets visible_line_color;
    a sample whose line color lands within ΔE 12 of one already used is moved in lightness (the
    nearest lightness, darker first on white, that is ΔE 12 from every line so far; failing that,
    the one farthest from them) and drawn with a dash pattern so the two stay distinguishable."""
    out, used = [], []
    lo, hi = (18.0, 58.0) if background == "light" else (60.0, 90.0)
    sign = -1.0 if background == "light" else 1.0

    def dist(c):
        return min((float(np.linalg.norm(np.subtract(c, u))) for u in used), default=1e9)

    for lab in labs:
        if lab is None:
            out.append((None, None))
            continue
        base = _hex_lab(visible_line_color(lab, background))
        cand, shifted = base, False
        if dist(base) < 11.5:
            shifted = True
            steps = sorted({s * k for k in range(1, 41) for s in (sign, -sign)}, key=lambda v: (abs(v), v * sign < 0))
            options = [(min(max(base[0] + st, lo), hi), base[1], base[2]) for st in steps]
            cand = next((c for c in options if dist(c) >= 11.5), None) or max(options, key=dist)
        hexc = rgb_hex(lab_to_srgb(*cand)[0])
        dash = None
        if shifted:
            n_dashed = sum(1 for _, d in out if d)
            dash = SAMPLE_DASHES[1 + n_dashed % (len(SAMPLE_DASHES) - 1)]
        used.append(_hex_lab(hexc))
        out.append((hexc, dash))
    return out


def spectral_line_styles(color: ColorData, columns: list, background: str = "light") -> dict:
    """{column: (hex, dash)} for a color's spectral columns (see line_styles). Columns whose
    L*a*b* can't be determined are left out (callers fall back to a palette)."""
    # The reference (standard) keeps its true color; samples that collide with it are the ones moved.
    order = sorted(columns, key=lambda c: not ({"ref", "reference", "standard"} & _tokens(c)))
    labs = [column_lab(color, c) for c in order]
    styles = dict(zip(order, line_styles(labs, background)))
    return {c: styles[c] for c in columns if styles[c][0] is not None}


def _hex_lab(hexc: str) -> tuple:
    """sRGB hex -> L*a*b* (D65), the inverse of lab_to_srgb."""
    v = np.array([int(hexc.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]) / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    xyz = np.linalg.inv(_XYZ_TO_LINEAR_SRGB) @ lin * 100.0 / _WHITE_D65
    eps, kappa = 216 / 24389, 24389 / 27
    f = np.where(xyz > eps, np.cbrt(xyz), (kappa * xyz + 16) / 116)
    return float(116 * f[1] - 16), float(500 * (f[0] - f[1])), float(200 * (f[1] - f[2]))


# ---------------------------------------------------------------------------
# Color matrix model + lossless exports
# ---------------------------------------------------------------------------

@dataclass
class Swatch:
    lab: tuple[float, float, float]
    rgb: tuple[int, int, int]
    in_gamut: bool

    @property
    def hex(self) -> str:
        return rgb_hex(self.rgb)


def color_matrix(color: ColorData) -> tuple[list[str], list[tuple[str, dict]]]:
    """Returns (illuminant columns, [(row label, {illum: Swatch})]). First row is the standard."""
    rows = []
    std = standard_lab(color)
    if std:
        rows.append((standard_row_label(color), {i: _swatch(v) for i, v in std.items()}))
    for t in color.trials:
        labs = trial_lab(color, t)
        if labs:
            rows.append((t.label, {i: _swatch(v) for i, v in labs.items()}))
    cols = [i for i in ILLUMINANTS if any(i in r for _, r in rows)]
    return cols, rows


def standard_row_label(color: ColorData) -> str:
    if color.standard_name:
        return color.standard_name.replace("_", " ")
    return "Standard"


def _swatch(lab) -> Swatch:
    rgb, ok = lab_to_srgb(*lab)
    return Swatch(lab=tuple(float(v) for v in lab), rgb=rgb, in_gamut=ok)


def matrix_svg(title: str, cols: list[str], rows: list[tuple[str, dict]], show_lab: bool = True) -> str:
    cell, r, label_w, top = 150, 56, 230, 90
    text_h = 46 if show_lab else 0
    w = label_w + cell * len(cols) + 20
    h = top + (cell + text_h) * len(rows) + 20
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
        f'font-family="Helvetica, Arial, sans-serif">',
        f'<rect width="{w}" height="{h}" fill="#FFFFFF"/>',
        f'<text x="20" y="36" font-size="22" fill="#171717">{_esc(title)}</text>',
    ]
    for j, ill in enumerate(cols):
        cx = label_w + cell * j + cell / 2
        parts.append(f'<text x="{cx}" y="{top - 14}" font-size="18" text-anchor="middle" fill="#171717">{ILLUMINANT_LABELS[ill]}</text>')
    for i, (label, sw) in enumerate(rows):
        cy = top + (cell + text_h) * i + cell / 2
        parts.append(f'<text x="20" y="{cy + 6}" font-size="18" fill="#171717">{_esc(label)}</text>')
        for j, ill in enumerate(cols):
            if ill not in sw:
                continue
            s = sw[ill]
            cx = label_w + cell * j + cell / 2
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{s.hex}" stroke="#D0D0D0" stroke-width="1"/>')
            if show_lab:
                L, a, b = s.lab
                flag = " *" if not s.in_gamut else ""
                parts.append(
                    f'<text x="{cx}" y="{cy + r + 22}" font-size="12" text-anchor="middle" fill="#444444">'
                    f'L {L:.2f}  a {a:.2f}  b {b:.2f}{flag}</text>'
                )
    if show_lab and any(not s.in_gamut for _, sw in rows for s in sw.values()):
        parts.append(f'<text x="20" y="{h - 6}" font-size="11" fill="#666666">* outside the sRGB gamut, shown at the nearest displayable colour</text>')
    parts.append("</svg>")
    return "".join(parts)


def matrix_pdf(title: str, cols: list[str], rows: list[tuple[str, dict]], show_lab: bool = True) -> bytes:
    """Vector PDF: every swatch is a filled circle with the exact sRGB value (no raster, no compression)."""
    from reportlab.lib.colors import Color
    from reportlab.pdfgen import canvas

    cell, r, label_w, top = 110, 42, 170, 80
    text_h = 30 if show_lab else 0
    w = label_w + cell * len(cols) + 30
    h = top + (cell + text_h) * len(rows) + 30
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w, h), pageCompression=0)
    c.setTitle(title)
    c.setFont("Helvetica", 16)
    c.drawString(20, h - 34, title)
    c.setFont("Helvetica", 13)
    for j, ill in enumerate(cols):
        c.drawCentredString(label_w + cell * j + cell / 2, h - top + 12, ILLUMINANT_LABELS[ill])
    for i, (label, sw) in enumerate(rows):
        cy = h - top - (cell + text_h) * i - cell / 2
        c.setFillColor(Color(0.09, 0.09, 0.09))
        c.setFont("Helvetica", 13)
        c.drawString(20, cy - 4, label)
        for j, ill in enumerate(cols):
            if ill not in sw:
                continue
            s = sw[ill]
            cx = label_w + cell * j + cell / 2
            c.setFillColorRGB(*(v / 255.0 for v in s.rgb))
            c.setStrokeColorRGB(0.82, 0.82, 0.82)
            c.circle(cx, cy, r, stroke=1, fill=1)
            if show_lab:
                L, a, b = s.lab
                c.setFillColor(Color(0.27, 0.27, 0.27))
                c.setFont("Helvetica", 8)
                c.drawCentredString(cx, cy - r - 14, f"L {L:.2f}  a {a:.2f}  b {b:.2f}{' *' if not s.in_gamut else ''}")
    c.showPage()
    c.save()
    return buf.getvalue()


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------------------
# Reference lighting
# ---------------------------------------------------------------------------

def load_reference_lighting(path: str) -> pd.DataFrame | None:
    if not os.path.exists(path):
        return None
    return pd.read_csv(path)
